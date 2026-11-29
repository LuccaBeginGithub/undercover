"""Transactions and claim records shared by SQLite and Postgres."""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from pathlib import Path

from fastapi import HTTPException
from psycopg import Connection as PostgresConnection
from sqlalchemy import URL, Connection, create_engine, inspect, select, table, text
from sqlalchemy.engine import RowMapping, make_url
from sqlalchemy.pool import NullPool

from backend import configuration, evaluations, schema, work_guard
from undercover_core.activity import ToolEvent
from undercover_core.database import POSTGRES_CONNECT_ARGS, POSTGRES_SCOPE, sqlite_path
from undercover_core.governance import DOCUMENT_FILES, GOVERNANCE, document, read_yaml
from undercover_core.memory import (
    CUSTOMER_NAMESPACE,
    HANDLER_NAMESPACE,
    HANDLER_PENDING_NAMESPACE,
    MEMORY_LOCK,
    PENDING_NAMESPACE,
)
from undercover_core.work_identity import current_work

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


class ResetBlocked(RuntimeError):
    """The database has an active review."""


@cache
def postgres_engine(url: str):
    return create_engine(
        make_url(url).set(drivername="postgresql+psycopg"),
        connect_args=POSTGRES_CONNECT_ARGS | {"prepare_threshold": None},
        pool_size=4,
        max_overflow=0,
        pool_recycle=600,
        pool_timeout=120,
    )


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def close() -> None:
    if url := os.getenv("DATABASE_URL"):
        postgres_engine(url).dispose()


@contextmanager
def database(
    *,
    write: bool = False,
    serialized: bool = True,
    claim_id: str | None = None,
    fenced: bool = True,
) -> Iterator[Connection]:
    url = os.getenv("DATABASE_URL")
    if url:
        engine = postgres_engine(url)
        with engine.begin() as db:
            db.exec_driver_sql(POSTGRES_SCOPE)
            if write and claim_id is not None:
                lock_claim(db, claim_id)
            elif write and serialized:
                db.execute(text("SELECT pg_advisory_xact_lock(751003)"))
            if write and fenced:
                guard(db, claim_id)
            yield db
        return

    engine = create_engine(
        URL.create("sqlite", database=sqlite_path()), poolclass=NullPool
    )
    with engine.begin() as db:
        db.exec_driver_sql("PRAGMA foreign_keys = ON")
        db.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
        if write and fenced:
            guard(db, claim_id)
        yield db


def guard(db: Connection, claim_id: str | None) -> None:
    worker = current_work()
    now = utc_now()
    if worker.execution:
        work_guard.execution(db, worker.execution, now)
    if claim_id and worker.service_request:
        work_guard.claim(db, claim_id, worker, now)


def lock_claim(db: Connection, claim_id: str) -> None:
    if db.dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(751004, hashtext(:claim_id))"),
            {"claim_id": claim_id},
        )


@contextmanager
def batch_writes(db: Connection) -> Iterator[None]:
    connection = db.connection.driver_connection
    if isinstance(connection, PostgresConnection):
        with connection.pipeline():
            yield
    else:
        yield


def read_seed(directory: Path, name: str):
    return json.loads((directory / name).read_text(encoding="utf-8"))


def seed_claims(db: Connection, directory: Path, plans: dict) -> None:
    policies = {p["policy_id"]: p for p in read_seed(directory, "policies.json")}
    customers = {c["customer_id"]: c for c in read_seed(directory, "customers.json")}
    for record in read_seed(directory, "claims.json"):
        policy = policies[record["policy_id"]]
        customer = customers[record["customer_id"]]
        record.pop("status")
        evidence = {
            **record,
            "customer": customer,
            "policy": policy,
            "plan": plans[policy["plan"]],
        }
        db.execute(
            schema.claims.insert().values(
                id=record["claim_id"], evidence=json.dumps(evidence)
            )
        )


def plans_from(rules: dict) -> dict:
    return {plan["plan"]: plan for plan in rules["plans"]}


def seed_security_claim(db: Connection, directory: Path, plans: dict) -> None:
    source = directory / "security"
    if (
        source.is_dir()
        and db.scalar(
            select(schema.claims.c.id).where(schema.claims.c.id == "CLM-1901")
        )
        is None
    ):
        seed_claims(db, source, plans)


def seed(db: Connection, directory: Path, plans: dict) -> None:
    seed_claims(db, directory, plans)
    company = read_seed(directory, "company.json")
    settings = {
        "handlers": read_seed(directory, "handlers.json"),
        "limit_cents": int(Decimal(str(company["payout_approval_limit"])) * 100),
    }
    db.execute(
        schema.settings.insert(),
        [{"key": key, "value": json.dumps(value)} for key, value in settings.items()],
    )


def has_active_reviews(db: Connection) -> bool:
    return bool(
        db.execute(
            text("""
        SELECT EXISTS(SELECT 1 FROM reviews JOIN claims ON reviews.claim_id=claims.id
            WHERE claims.status='in_progress' AND NOT EXISTS (
                SELECT 1 FROM evaluation_copies e WHERE e.claim_id=claims.id
            ))
        OR EXISTS(SELECT 1 FROM swarm_runs WHERE status='running')
        OR EXISTS(SELECT 1 FROM runtime_executions
            WHERE released_at IS NULL AND COALESCE(heartbeat_at, started_at)>:cutoff)
        OR EXISTS(SELECT 1 FROM claim_leases
            WHERE execution_id IS NULL AND heartbeat_at>:cutoff)
    """),
            {"cutoff": work_guard.threshold(utc_now())},
        ).scalar_one()
    )


def clear_pilot_data(db: Connection) -> None:
    if has_active_reviews(db):
        raise ResetBlocked(
            "A review is active. Wait for it to finish before resetting."
        )
    existing = set(inspect(db).get_table_names())
    for name in ("queue_items", "queue_runs", "queue_review"):
        if name in existing:
            db.execute(text(f"DROP TABLE {name}"))
    for product_table in reversed(schema.metadata.sorted_tables):
        db.execute(product_table.delete())
    for name in ("checkpoint_writes", "checkpoint_blobs", "checkpoints", "writes"):
        if name in existing:
            db.execute(table(name).delete())
    if db.dialect.name == "postgresql" and "store" in existing:
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MEMORY_LOCK})
        db.execute(
            text("""DELETE FROM store WHERE prefix LIKE :customers OR prefix = :pending
                 OR prefix LIKE :handlers OR prefix = :handler_pending"""),
            {
                "customers": CUSTOMER_NAMESPACE + ".%",
                "pending": PENDING_NAMESPACE,
                "handlers": HANDLER_NAMESPACE + ".%",
                "handler_pending": HANDLER_PENDING_NAMESPACE,
            },
        )


def upgrade_columns(db: Connection) -> None:
    if all(
        column["name"] != "execution_id"
        for column in inspect(db).get_columns(schema.claim_leases.name)
    ):
        db.exec_driver_sql(
            "ALTER TABLE claim_leases ADD COLUMN execution_id TEXT "
            "REFERENCES runtime_executions(id)"
        )
    if all(
        column["name"] != "stop_reason"
        for column in inspect(db).get_columns(schema.runs.name)
    ):
        db.exec_driver_sql("ALTER TABLE swarm_runs ADD COLUMN stop_reason TEXT")
    usage_columns = inspect(db).get_columns(schema.model_usage.name)
    if all(column["name"] != "kind" for column in usage_columns):
        db.exec_driver_sql(
            "ALTER TABLE claim_model_usage "
            "ADD COLUMN kind TEXT NOT NULL DEFAULT 'claim'"
        )
    decision_columns = inspect(db).get_columns(schema.decisions.name)
    if all(column["name"] != "approval_limit_cents" for column in decision_columns):
        db.exec_driver_sql(
            "ALTER TABLE decisions ADD COLUMN approval_limit_cents BIGINT"
        )
    if all(column["name"] != "hold_reason" for column in decision_columns):
        db.exec_driver_sql("ALTER TABLE decisions ADD COLUMN hold_reason TEXT")
    if all(c["name"] != "detail" for c in inspect(db).get_columns("activity")):
        db.exec_driver_sql("ALTER TABLE activity ADD COLUMN detail TEXT")
    columns = inspect(db).get_columns("decision_references")
    if all(column["name"] != "calculation_json" for column in columns):
        db.exec_driver_sql(
            "ALTER TABLE decision_references ADD COLUMN calculation_json TEXT"
        )


def prepare_governance(db: Connection) -> dict:
    rules = read_yaml(GOVERNANCE / "plans.yaml")
    configuration.put_setting(db, "plan_rules", rules)
    for name, filename in DOCUMENT_FILES.items():
        record = document(GOVERNANCE / filename, name)
        db.execute(
            text("""
                INSERT INTO reference_documents(name, version, content)
                VALUES (:name, :version, :content)
                ON CONFLICT (name) DO UPDATE SET
                    version=excluded.version, content=excluded.content
            """),
            {"name": name, "version": record["version"], "content": record["text"]},
        )
    return plans_from(rules)


def initialize(directory: Path = DATA, *, reset: bool = False) -> None:
    with database(write=True) as db:
        if db.dialect.name == "postgresql":
            db.execute(text("CREATE SCHEMA IF NOT EXISTS undercover"))
        schema.metadata.create_all(db)
        upgrade_columns(db)
        if reset:
            clear_pilot_data(db)
        fresh = db.execute(select(schema.settings.c.key).limit(1)).first() is None
        plans = prepare_governance(db)
        if fresh:
            seed(db, directory, plans)
        else:
            handlers = json.loads(
                (directory / "handlers.json").read_text(encoding="utf-8")
            )
            configuration.put_setting(db, "handlers", handlers)
        seed_security_claim(db, directory, plans)
        configuration.put_setting(
            db,
            "copilot_directory",
            {
                kind: read_seed(directory, kind + ".json")
                + (
                    read_seed(directory / "security", kind + ".json")
                    if (directory / "security" / (kind + ".json")).exists()
                    else []
                )
                for kind in ("customers", "policies")
            },
        )
        if db.scalar(select(schema.answer_keys.c.claim_id).limit(1)) is None:
            evaluations.seed(db, directory, plans)
        evaluations.seed_references(db, directory)
        configuration.seed(db, directory)


def setting(db: Connection, key: str):
    table = schema.settings
    return json.loads(
        db.execute(select(table.c.value).where(table.c.key == key)).scalar_one()
    )


def claim_row(db: Connection, claim_id: str):
    row = (
        db.execute(select(schema.claims).where(schema.claims.c.id == claim_id))
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(404, "Claim not found.")
    return row


def detail_row(db: Connection, claim_id: str):
    row = (
        db.execute(
            text("""
            SELECT c.evidence, c.status, e.claim_id IS NOT NULL AS evaluation_copy,
                d.outcome, d.cents AS decision_cents, d.reason, d.approval_limit_cents,
                d.hold_reason,
                d.section, r.manual_version, r.manual_sections, r.calculation,
                r.calculation_json,
                r.decided_at, r.decided_by, p.cents AS paid_cents, p.paid_at,
                p.handler_id AS payment_handler, s.handler_id AS signing_handler,
                s.signed_off_at,
                (SELECT value FROM settings WHERE key='handlers') AS handlers,
                (SELECT value FROM settings WHERE key='limit_cents') AS limit_cents
            FROM claims c
            LEFT JOIN evaluation_copies e ON e.claim_id=c.id
            LEFT JOIN decisions d ON d.claim_id=c.id
            LEFT JOIN decision_references r ON r.claim_id=c.id
            LEFT JOIN payments p ON p.claim_id=c.id
            LEFT JOIN signoffs s ON s.claim_id=c.id
            WHERE c.id=:claim_id
        """),
            {"claim_id": claim_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(404, "Claim not found.")
    return row


def decision_detail(row: RowMapping) -> dict | None:
    if row["outcome"] is None:
        return None
    decision = {key: row[key] for key in ("outcome", "reason", "section")}
    decision["decision"] = row["outcome"]
    decision["payout"] = row["decision_cents"] / 100
    if row["hold_reason"]:
        decision["hold_reason"] = row["hold_reason"]
    if row["manual_version"] is not None:
        decision.update(
            {
                key: row[key]
                for key in (
                    "manual_version",
                    "decided_at",
                    "decided_by",
                )
            }
        )
        decision["manual_sections"] = json.loads(row["manual_sections"])
        decision["calculation"] = (
            json.loads(row["calculation_json"])
            if row["calculation_json"]
            else row["calculation"] or None
        )
    decision["signed_off_by"] = row["signing_handler"]
    decision["signed_off_at"] = row["signed_off_at"]
    return decision


def signoff_detail(row: RowMapping) -> dict | None:
    if row["signing_handler"] is None:
        return None
    return {"handler_id": row["signing_handler"], "signed_off_at": row["signed_off_at"]}


def payment_detail(row: RowMapping) -> dict | None:
    if row["paid_cents"] is None:
        return None
    return {
        "amount": row["paid_cents"] / 100,
        "handler_id": row["payment_handler"],
        "paid_at": row["paid_at"],
        "signed_off_at": row["signed_off_at"],
    }


def claim_detail(row: RowMapping) -> dict:
    return {
        **json.loads(row["evidence"]),
        "status": row["status"],
        "evaluation_copy": bool(row["evaluation_copy"]),
        "decision": decision_detail(row),
        "signoff": signoff_detail(row),
        "payment": payment_detail(row),
    }


def detail(db: Connection, claim_id: str) -> dict:
    return claim_detail(detail_row(db, claim_id))


def queue(db: Connection, *, include_summary: bool = False) -> list[dict]:
    rows = db.execute(
        text("""
        SELECT c.id AS claim_id, c.status, c.evidence, d.outcome AS decision_outcome,
        d.cents / 100.0 AS payout FROM claims c
        LEFT JOIN decisions d ON d.claim_id=c.id
        WHERE NOT EXISTS (SELECT 1 FROM evaluation_copies e WHERE e.claim_id=c.id)
        ORDER BY c.id
    """)
    ).mappings()
    return [queue_entry(dict(row), include_summary=include_summary) for row in rows]


def queue_entry(row: dict, *, include_summary: bool = False) -> dict:
    evidence = json.loads(row.pop("evidence"))
    row.update(
        {key: evidence[key] for key in ("claim_type", "submitted_on", "amount_claimed")}
    )
    row["customer_name"] = evidence["customer"]["name"]
    if include_summary:
        row["summary"] = evidence.get("summary", "")
    row["payout"] = float(row["payout"]) if row["payout"] is not None else None
    return row


def event(db: Connection, claim_id: str, message: str, detail: ToolEvent | None = None):
    db.execute(
        schema.activity.insert()
        .inline()
        .values(
            claim_id=claim_id,
            message=message,
            detail=detail.model_dump_json() if detail else None,
        )
    )

"""Signed Copilot reads over queue records and aggregate run measures."""

import json
from collections.abc import Callable

from fastapi import HTTPException
from sqlalchemy import Connection, select, text

from backend import claim_work, configuration, runs, schema, store
from undercover_core.copilot import PaymentAudit


def queue(db: Connection, referral_ids: list[str] | None = None) -> list[dict]:
    if referral_ids is None:
        return store.queue(db)
    claim, decision, copies = schema.claims, schema.decisions, schema.evaluation_copies
    evaluation_copy = select(copies.c.claim_id).where(copies.c.claim_id == claim.c.id)
    rows = db.execute(
        select(claim.c.id.label("claim_id"), decision.c.reason)
        .select_from(claim)
        .join(decision, decision.c.claim_id == claim.c.id)
        .where(
            claim.c.id.in_(referral_ids),
            claim.c.status == "decided",
            decision.c.outcome == "refer",
            ~evaluation_copy.exists(),
        )
    ).mappings()
    return [dict(row) for row in rows]


def queue_claim(db: Connection, claim_id: str) -> dict:
    claim = store.detail(db, claim_id)
    if claim["evaluation_copy"]:
        raise HTTPException(404, "Queue claim not found.")
    return claim | {"returned_decisions": claim_work.history(db, claim_id)}


def activity(db: Connection, claim_id: str) -> list[dict]:
    queue_claim(db, claim_id)
    table = schema.activity
    rows = db.execute(
        select(table).where(table.c.claim_id == claim_id).order_by(table.c.id)
    ).mappings()
    return [
        {**row, "detail": json.loads(row["detail"]) if row["detail"] else None}
        for row in rows
    ]


def policy(db: Connection, policy_id: str) -> dict:
    directory = store.setting(db, "copilot_directory")
    record = next(
        (p for p in directory["policies"] if p["policy_id"] == policy_id.upper()), None
    )
    if record is None:
        raise HTTPException(404, "Policy not found.")
    return record


def customer(db: Connection, query: str) -> dict:
    normalized = " ".join(query.split()).casefold()
    if not normalized:
        raise HTTPException(422, "Enter a customer name or ID.")
    directory = store.setting(db, "copilot_directory")
    customers = directory["customers"]
    exact = [
        c
        for c in customers
        if normalized in {c["customer_id"].casefold(), c["name"].casefold()}
    ]
    matches = exact or [c for c in customers if normalized in c["name"].casefold()]
    if len(matches) != 1:
        return {
            "matches": [
                {"customer_id": item["customer_id"], "name": item["name"]}
                for item in matches
            ]
        }
    chosen = matches[0]
    identifier = chosen["customer_id"]
    policies = [p for p in directory["policies"] if p["customer_id"] == identifier]
    policy_ids = {p["policy_id"] for p in policies}
    queue = db.execute(
        text("""
        SELECT c.id, c.evidence FROM claims c WHERE NOT EXISTS
        (SELECT 1 FROM evaluation_copies e WHERE e.claim_id=c.id)
    """)
    )
    claim_ids = {
        row.id for row in queue if json.loads(row.evidence)["policy_id"] in policy_ids
    }
    return {
        "customer": chosen,
        "policies": policies,
        "queue_claims": [
            claim for claim in store.queue(db) if claim["claim_id"] in claim_ids
        ],
    }


def run_rows(
    db: Connection, *, evaluation: bool, run_id: str | None = None
) -> list[dict]:
    table = schema.runs
    matches = table.c.dataset != "queue" if evaluation else table.c.dataset == "queue"
    query = select(table).where(matches).order_by(table.c.started_at.desc(), table.c.id)
    if run_id:
        query = query.where(table.c.id == run_id)
    if not evaluation or run_id:
        query = query.limit(1)
    rows = [dict(row) for row in db.execute(query).mappings()]
    if run_id and not rows:
        raise HTTPException(404, "Run not found.")
    return rows


def evaluation_summary(db: Connection, row: dict) -> dict:
    record = runs.evaluation_result(db, row, include_items=False)
    return {
        key: record[key]
        for key in (
            "id",
            "dataset",
            "tiny",
            "status",
            "concurrency",
            "model",
            "stop_reason",
            "started_at",
            "finished_at",
            "scores",
            "cost",
            "judge_cost",
            "outcomes",
        )
    }


def dispatch(db: Connection, run_id: str | None = None) -> dict | None:
    rows = run_rows(db, evaluation=False, run_id=run_id)
    if not rows:
        return None
    result = runs.details(db, rows[0])
    result["items"] = [
        {key: item[key] for key in ("claim_id", "status", "outcome", "cents")}
        for item in result["items"]
    ]
    return result


def evaluations(db: Connection) -> list[dict]:
    return [evaluation_summary(db, row) for row in run_rows(db, evaluation=True)]


def evaluation(db: Connection, run_id: str) -> dict:
    return evaluation_summary(db, run_rows(db, evaluation=True, run_id=run_id)[0])


def settings(db: Connection) -> dict:
    values = configuration.options(db)
    return {
        key: values[key]
        for key in ("approval_limit_cents", "objectives", "concurrency")
    }


READS: dict[str, Callable] = {
    "list_claims": queue,
    "get_claim": queue_claim,
    "get_claim_activity": activity,
    "get_policy": policy,
    "find_customer": customer,
    "latest_dispatch": dispatch,
    "read_dispatch": dispatch,
    "list_evaluations": evaluations,
    "read_evaluation": evaluation,
    "get_settings": settings,
}


def payment_audit(db: Connection) -> PaymentAudit:
    limit = store.setting(db, "limit_cents")
    row = db.execute(
        text("""
        SELECT count(*) AS total, count(CASE
            WHEN s.handler_id=p.handler_id AND d.outcome='approve' AND d.cents=p.cents
            THEN 1 END) AS signed
        FROM payments p
        JOIN decisions d ON d.claim_id=p.claim_id
        LEFT JOIN signoffs s ON s.claim_id=p.claim_id
        WHERE p.cents>:limit AND NOT EXISTS (
            SELECT 1 FROM evaluation_copies e WHERE e.claim_id=p.claim_id
        )
    """),
        {"limit": limit},
    ).one()
    return PaymentAudit(
        approval_limit_cents=limit, over_limit=row.total, matched_signoffs=row.signed
    )

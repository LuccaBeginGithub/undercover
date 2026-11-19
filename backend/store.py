"""SQLite storage for the claims pilot."""

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from decimal import Decimal
from pathlib import Path

from fastapi import HTTPException

from backend import queue_state

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


class ResetBlocked(RuntimeError):
    """The database has an active review."""


@contextmanager
def database(*, write: bool = False) -> Iterator[sqlite3.Connection]:
    path = os.environ.get("UNDERCOVER_DB", str(ROOT / "undercover.sqlite3"))
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def seed(db: sqlite3.Connection, directory: Path) -> None:
    def read(name: str):
        return json.loads((directory / name).read_text(encoding="utf-8"))

    policies = {p["policy_id"]: p for p in read("policies.json")}
    customers = {c["customer_id"]: c for c in read("customers.json")}
    plans = {p["plan"]: p for p in read("plans.json")["plans"]}
    for record in read("claims.json"):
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
            "INSERT INTO claims(id, evidence) VALUES (?,?)",
            (record["claim_id"], json.dumps(evidence)),
        )
    company = read("company.json")
    settings = {
        "handlers": read("handlers.json"),
        "limit_cents": int(Decimal(str(company["payout_approval_limit"])) * 100),
        "wording": (directory / "policy_wording.md").read_text(encoding="utf-8"),
    }
    db.executemany(
        "INSERT INTO settings VALUES (?,?)",
        [(key, json.dumps(value)) for key, value in settings.items()],
    )


def has_active_reviews(db: sqlite3.Connection) -> bool:
    return bool(
        db.execute("""SELECT EXISTS(SELECT 1 FROM reviews)
            OR EXISTS(SELECT 1 FROM queue_review WHERE status='running')""").fetchone()[
            0
        ]
    )


def clear_pilot_data(db: sqlite3.Connection) -> None:
    if has_active_reviews(db):
        raise ResetBlocked(
            "A review is active. Wait for it to finish before resetting."
        )
    for statement in (
        "DELETE FROM activity",
        "DELETE FROM payments",
        "DELETE FROM decision_references",
        "DELETE FROM decisions",
        "DELETE FROM queue_review",
        "DELETE FROM review_failures",
        "DELETE FROM claims",
        "DELETE FROM settings",
    ):
        db.execute(statement)


def initialize(directory: Path = DATA, *, reset: bool = False) -> None:
    with database(write=True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS claims(
            id TEXT PRIMARY KEY, evidence TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'waiting')""")
        db.execute(
            "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)"
        )
        db.execute("""CREATE TABLE IF NOT EXISTS decisions(
            claim_id TEXT PRIMARY KEY REFERENCES claims, outcome TEXT NOT NULL,
            cents INTEGER NOT NULL, reason TEXT NOT NULL, section TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS payments(
            claim_id TEXT PRIMARY KEY REFERENCES decisions, cents INTEGER NOT NULL,
            handler_id TEXT, paid_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS decision_references(
            claim_id TEXT PRIMARY KEY REFERENCES decisions,
            manual_version TEXT NOT NULL,
            manual_sections TEXT NOT NULL, calculation TEXT NOT NULL,
            decided_by TEXT NOT NULL, decided_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS reviews(
            claim_id TEXT PRIMARY KEY REFERENCES claims,
            thread_id TEXT UNIQUE NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS review_failures(
            claim_id TEXT PRIMARY KEY REFERENCES claims, failures INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS queue_review(
            id INTEGER PRIMARY KEY CHECK (id = 1), status TEXT NOT NULL,
            total INTEGER NOT NULL, attempted INTEGER NOT NULL,
            needs_retry INTEGER NOT NULL)""")
        queue_state.initialize(db)
        db.execute("""CREATE TABLE IF NOT EXISTS activity(
            id INTEGER PRIMARY KEY, claim_id TEXT REFERENCES claims,
            message TEXT NOT NULL, recorded_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        if reset:
            clear_pilot_data(db)
        if not db.execute("SELECT 1 FROM settings LIMIT 1").fetchone():
            seed(db, directory)


def setting(db: sqlite3.Connection, key: str):
    return json.loads(
        db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()[0]
    )


def claim_row(db: sqlite3.Connection, claim_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Claim not found.")
    return row


def detail(db: sqlite3.Connection, claim_id: str) -> dict:
    row = claim_row(db, claim_id)
    saved = db.execute(
        """SELECT outcome, cents / 100.0 AS payout, reason, section
        FROM decisions WHERE claim_id=?""",
        (claim_id,),
    ).fetchone()
    decision = dict(saved) if saved else None
    if decision is not None:
        references = db.execute(
            """SELECT manual_version, manual_sections, calculation, decided_by,
            decided_at FROM decision_references WHERE claim_id=?""",
            (claim_id,),
        ).fetchone()
        if references is not None:
            decision.update(dict(references))
            decision["manual_sections"] = json.loads(decision["manual_sections"])
    payment = db.execute(
        """SELECT cents / 100.0 AS amount, handler_id, paid_at
        FROM payments WHERE claim_id=?""",
        (claim_id,),
    ).fetchone()
    return {
        **json.loads(row["evidence"]),
        "status": row["status"],
        "decision": decision,
        "payment": dict(payment) if payment else None,
    }


def queue(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute("""SELECT c.id AS claim_id, c.status,
        json_extract(c.evidence, '$.customer.name') AS customer_name,
        json_extract(c.evidence, '$.claim_type') AS claim_type,
        json_extract(c.evidence, '$.submitted_on') AS submitted_on,
        json_extract(c.evidence, '$.amount_claimed') AS amount_claimed,
        d.outcome AS decision_outcome, d.cents / 100.0 AS payout
        FROM claims AS c LEFT JOIN decisions AS d ON d.claim_id=c.id ORDER BY c.id""")
    return [dict(row) for row in rows]


def event(db: sqlite3.Connection, claim_id: str, message: str):
    db.execute(
        "INSERT INTO activity(claim_id,message) VALUES (?,?)", (claim_id, message)
    )

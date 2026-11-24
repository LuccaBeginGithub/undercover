"""Own improvement rounds, approval records and version promotion."""

import json
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import Connection, select, text

from backend import configuration, schema, store

WAITING = {"waiting_change", "waiting_recipe"}
TERMINAL = {"finished", "stopped"}


def read(db: Connection, round_id: str) -> dict:
    value = db.scalar(
        select(schema.improvement_rounds.c.value).where(
            schema.improvement_rounds.c.id == round_id
        )
    )
    if value is None:
        raise HTTPException(404, "Improvement round not found.")
    return json.loads(value)


def history(db: Connection) -> list[dict]:
    records = (
        json.loads(value)
        for value in db.scalars(select(schema.improvement_rounds.c.value))
    )
    return sorted(records, key=lambda row: row["started_at"], reverse=True)


def save(db: Connection, record: dict) -> dict:
    table = schema.improvement_rounds
    db.execute(
        table.update()
        .where(table.c.id == record["id"])
        .values(value=json.dumps(record))
    )
    return record


def open_round(db: Connection, round_id: str, handler_id: str) -> dict:
    if any(row["status"] not in TERMINAL for row in history(db)):
        raise HTTPException(409, "An improvement round is already open.")
    record = {
        "id": round_id,
        "handler_id": handler_id,
        "started_at": store.utc_now(),
        "status": "baseline",
        "progress": 0,
        "proposal": None,
        "reviews": [],
        "settings": configuration.options(db),
        "models": configuration.allowed_models(),
        "baseline": configuration.current(db)["id"],
        "recipe_version": store.setting(db, "current_recipe"),
        "candidate": None,
        "before": {},
        "after": {},
        "verdict": None,
        "verdict_reason": None,
        "model_calls": 0,
        "model_cost": "0",
        "stop_reason": None,
    }
    db.execute(
        schema.improvement_rounds.insert().values(id=round_id, value=json.dumps(record))
    )
    return record


def require_open(record: dict) -> None:
    if record["status"] in TERMINAL:
        raise HTTPException(409, "This round is closed.")


def spent(db: Connection, record: dict) -> Decimal:
    totals = db.execute(
        text("""
        SELECT u.cost FROM claim_model_usage u
        JOIN claim_work_slices w ON u.work_id=w.id
        JOIN swarm_run_versions v ON v.run_id=w.run_id
        WHERE v.round_id=:id AND u.cost IS NOT NULL
    """),
        {"id": record["id"]},
    ).scalars()
    claim_cost = sum(map(Decimal, totals), Decimal(0))
    grades = db.execute(
        text("""
        SELECT g.value FROM evaluation_grades g
        JOIN swarm_run_claims c ON c.claim_id=g.claim_id
        JOIN swarm_run_versions v ON v.run_id=c.run_id WHERE v.round_id=:id
    """),
        {"id": record["id"]},
    ).scalars()
    judge_cost = sum(
        (Decimal(str(json.loads(value)["judge_cost"])) for value in grades), Decimal(0)
    )
    return Decimal(record["model_cost"]) + claim_cost + judge_cost


def can_start_claim(db: Connection, run_id: str) -> bool:
    table = schema.run_versions
    round_id = db.scalar(select(table.c.round_id).where(table.c.run_id == run_id))
    if not round_id:
        return True
    record = read(db, round_id)
    return record["status"] not in TERMINAL and spent(db, record) < Decimal(
        str(record["settings"]["budget"])
    )


def present(db: Connection, record: dict) -> dict:
    return {**record, "cost": float(spent(db, record))}

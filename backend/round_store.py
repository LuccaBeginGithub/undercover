"""Own improvement rounds, approval records and version promotion."""

import json
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import JSON, Connection, bindparam, cast, func, select, text

from backend import configuration, schema, store

TECHNICAL_STOP = "The agent could not complete the round."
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


def active(db: Connection) -> dict | None:
    value = schema.improvement_rounds.c.value
    status = (
        cast(value, JSON)["status"].as_string()
        if db.dialect.name == "postgresql"
        else func.json_extract(value, "$.status")
    )
    record = db.scalar(select(value).where(status.not_in(TERMINAL)).limit(1))
    return json.loads(record) if record is not None else None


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


def reopen_before_evaluation(db: Connection, round_id: str, handler_id: str) -> None:
    record = read(db, round_id)
    if (
        record["status"] != "stopped"
        or record["stop_reason"] != TECHNICAL_STOP
        or record["candidate"] is None
        or record["progress"] != 0
        or record["verdict"] is not None
    ):
        raise HTTPException(409, "This round cannot resume before evaluation.")
    bindings = schema.run_versions
    if (
        db.scalar(
            select(bindings.c.run_id)
            .where(
                bindings.c.round_id == round_id,
                bindings.c.version == record["candidate"],
            )
            .limit(1)
        )
        is not None
    ):
        raise HTTPException(409, "The candidate already has an evaluation run.")
    if (
        any(row["status"] not in TERMINAL for row in history(db))
        or db.scalar(
            select(schema.runs.c.id).where(schema.runs.c.status == "running").limit(1)
        )
        is not None
    ):
        raise HTTPException(409, "Another round, dispatch or evaluation is active.")
    if (
        store.setting(db, "current_config") != record["baseline"]
        or store.setting(db, "current_recipe") != record["recipe_version"]
    ):
        raise HTTPException(409, "The active configuration or recipe has changed.")
    audit = record.get("recoveries", [])
    audit.append(
        {
            "handler_id": handler_id,
            "at": store.utc_now(),
            "reason": record["stop_reason"],
        }
    )
    save(db, record | {"status": "working", "stop_reason": None, "recoveries": audit})


def require_open(record: dict) -> None:
    if record["status"] in TERMINAL:
        raise HTTPException(409, "This round is closed.")


def postgres_spending(db: Connection, round_ids: list[str]) -> dict[str, Decimal]:
    rows = db.execute(
        text("""
        SELECT round_id, SUM(cost) FROM (
            SELECT v.round_id, CAST(u.cost AS NUMERIC) AS cost
            FROM claim_model_usage u JOIN claim_work_slices w ON u.work_id=w.id
            JOIN swarm_run_versions v ON v.run_id=w.run_id
            WHERE v.round_id IN :ids AND u.cost IS NOT NULL
            UNION ALL
            SELECT v.round_id, CAST(CAST(g.value AS JSON)->>'judge_cost' AS NUMERIC)
            FROM evaluation_grades g JOIN swarm_run_claims c ON c.claim_id=g.claim_id
            JOIN swarm_run_versions v ON v.run_id=c.run_id
            WHERE v.round_id IN :ids
        ) AS charges GROUP BY round_id
    """).bindparams(bindparam("ids", expanding=True)),
        {"ids": round_ids},
    )
    return {round_id: cost for round_id, cost in rows}


def spending(db: Connection, records: list[dict]) -> dict[str, Decimal]:
    costs = {record["id"]: Decimal(record["model_cost"]) for record in records}
    if not costs:
        return costs
    if db.dialect.name == "postgresql":
        for round_id, cost in postgres_spending(db, list(costs)).items():
            costs[round_id] += cost
        return costs
    totals = db.execute(
        text("""
        SELECT v.round_id, u.cost FROM claim_model_usage u
        JOIN claim_work_slices w ON u.work_id=w.id
        JOIN swarm_run_versions v ON v.run_id=w.run_id
        WHERE v.round_id IN :ids AND u.cost IS NOT NULL
    """).bindparams(bindparam("ids", expanding=True)),
        {"ids": list(costs)},
    )
    for round_id, cost in totals:
        costs[round_id] += Decimal(cost)
    grades = db.execute(
        text("""
        SELECT v.round_id, g.value FROM evaluation_grades g
        JOIN swarm_run_claims c ON c.claim_id=g.claim_id
        JOIN swarm_run_versions v ON v.run_id=c.run_id WHERE v.round_id IN :ids
    """).bindparams(bindparam("ids", expanding=True)),
        {"ids": list(costs)},
    )
    for round_id, value in grades:
        costs[round_id] += Decimal(str(json.loads(value)["judge_cost"]))
    return costs


def spent(db: Connection, record: dict) -> Decimal:
    return spending(db, [record])[record["id"]]


def can_start_claim(db: Connection, run_id: str) -> bool:
    table = schema.run_versions
    round_id = db.scalar(select(table.c.round_id).where(table.c.run_id == run_id))
    if not round_id:
        return True
    record = read(db, round_id)
    return record["status"] not in TERMINAL and spent(db, record) < Decimal(
        str(record["settings"]["budget"])
    )


def present_many(db: Connection, records: list[dict]) -> list[dict]:
    costs = spending(db, records)
    return [
        {key: value for key, value in record.items() if key != "pending_work"}
        | {"cost": float(costs[record["id"]])}
        for record in records
    ]


def present(db: Connection, record: dict) -> dict:
    return present_many(db, [record])[0]

"""Read historical evaluation costs without assembling full scorecards."""

import json
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import Connection, text


def high_costs(db: Connection) -> dict[str, Decimal]:
    summaries = (
        db.execute(
            text("""
        WITH finished AS (
            SELECT id, model FROM swarm_runs
            WHERE dataset <> 'queue' AND status = 'finished'
        ), claim_counts AS (
            SELECT m.run_id, COUNT(*) AS size FROM swarm_run_claims m
            JOIN finished f ON f.id = m.run_id GROUP BY m.run_id
        ), model_costs AS (
            SELECT w.run_id, SUM(CAST(u.cost AS NUMERIC)) AS cost
            FROM claim_model_usage u JOIN claim_work_slices w ON w.id = u.work_id
            JOIN finished f ON f.id = w.run_id GROUP BY w.run_id
        )
        SELECT f.id, f.model, c.size, COALESCE(m.cost, 0) AS cost
        FROM finished f JOIN claim_counts c ON c.run_id = f.id
        LEFT JOIN model_costs m ON m.run_id = f.id
    """)
        )
        .mappings()
        .all()
    )
    judges = db.execute(
        text("""
        SELECT m.run_id, g.value
        FROM evaluation_grades g JOIN swarm_run_claims m ON m.claim_id = g.claim_id
        JOIN swarm_runs r ON r.id = m.run_id
        WHERE r.dataset <> 'queue' AND r.status = 'finished'
    """)
    )
    judge_cost: defaultdict[str, Decimal] = defaultdict(Decimal)
    for run_id, value in judges:
        judge_cost[run_id] += Decimal(str(json.loads(value)["judge_cost"]))
    per_model: dict[str, Decimal] = {}
    for row in summaries:
        cost = (Decimal(str(row["cost"])) + judge_cost[row["id"]]) / row["size"]
        per_model[row["model"]] = max(per_model.get(row["model"], Decimal(0)), cost)
    return per_model

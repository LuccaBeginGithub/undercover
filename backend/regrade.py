"""Recheck saved evaluations without changing their original round records."""

import argparse
import json
import os
from decimal import Decimal

from dotenv import load_dotenv
from sqlalchemy import Connection, select

from backend import evaluations, judge, round_store, runs, schema, store
from undercover_core.model_choice import free_model


def require_idle(db: Connection) -> None:
    if any(
        row["status"] not in round_store.TERMINAL for row in round_store.history(db)
    ):
        raise RuntimeError("Finish the active improvement round before regrading.")


def saved_evaluation(db: Connection, run_id: str) -> dict:
    table = schema.runs
    row = (
        db.execute(
            select(table).where(
                table.c.id == run_id,
                table.c.status == "finished",
                table.c.dataset != "queue",
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ValueError(f"Finished evaluation {run_id} not found.")
    if free_model(row["model"]):
        raise ValueError("Free-model evaluations do not use the judge.")
    return runs.evaluation_result(db, dict(row), include_items=True)


def add_grades(record: dict, items: list[dict], claim_model: str) -> dict:
    saved = dict(record["grades"])
    pending = [item for item in items if item["claim_id"] not in saved]
    grades = judge.grade_batch(pending, claim_model)
    for item, grade in zip(pending, grades, strict=True):
        if grade["grade"] is not None:
            saved[item["claim_id"]] = grade
    cost = Decimal(record["cost"]) + sum(
        Decimal(str(grade["judge_cost"])) for grade in grades
    )
    return record | {
        "grades": saved,
        "complete": len(saved) == len(items),
        "cost": str(cost),
    }


def regrade(run_id: str) -> dict:
    model = judge.model_name()
    with store.database() as db:
        require_idle(db)
        result = saved_evaluation(db, run_id)
        previous = evaluations.regrade_records(db, run_id).get(model)
    if previous and previous["complete"]:
        return previous
    record = previous or {"model": model, "grades": {}, "cost": "0"}
    record = add_grades(record, result["items"], result["model"])
    table = schema.regrades
    with store.database(write=True) as db:
        require_idle(db)
        checks = evaluations.regrade_records(db, run_id)
        if checks.get(model) != previous:
            raise RuntimeError(f"Evaluation {run_id} was regraded by another process.")
        value = json.dumps({"checks": checks | {model: record}})
        if checks:
            db.execute(
                table.update().where(table.c.run_id == run_id).values(value=value)
            )
        else:
            db.execute(table.insert().values(run_id=run_id, value=value))
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_ids", nargs="+")
    args = parser.parse_args()
    load_dotenv()
    if not os.getenv("OPENROUTER_API_KEY"):
        parser.error("OPENROUTER_API_KEY is required.")
    with store.database(write=True) as db:
        schema.regrades.create(db, checkfirst=True)
    incomplete = []
    for run_id in dict.fromkeys(args.run_ids):
        record = regrade(run_id)
        print(
            f"{run_id} {record['model']} {len(record['grades'])} graded, "
            f"${record['cost']}",
            flush=True,
        )
        if not record["complete"]:
            incomplete.append(run_id)
    if incomplete:
        raise SystemExit("Incomplete judge rechecks: " + ", ".join(incomplete))


if __name__ == "__main__":
    main()

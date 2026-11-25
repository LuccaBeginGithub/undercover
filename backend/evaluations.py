"""Seed labelled datasets, create review copies and score saved decisions."""

import json
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import Connection, select, text

from backend import judge, schema

PAYOUT_TOLERANCE_CENTS = 100

SETS = {
    "evaluation": ("claims.json", "decisions.json"),
    "held_out": ("evals/held_out_claims.json", "held_out_decisions.json"),
}


def seed(db: Connection, directory: Path) -> None:
    if not (directory / "evals").is_dir():
        return
    policies = {row["policy_id"]: row for row in read(directory / "policies.json")}
    customers = {row["customer_id"]: row for row in read(directory / "customers.json")}
    plans = {row["plan"]: row for row in read(directory / "plans.json")["plans"]}
    for dataset, (claims_path, labels_path) in SETS.items():
        sources = []
        for row in read(directory / claims_path):
            policy = policies[row["policy_id"]]
            row.pop("status", None)
            evidence = dict(
                row,
                policy=policy,
                plan=plans[policy["plan"]],
                customer=customers[row["customer_id"]],
            )
            sources.append(
                dict(
                    claim_id=row["claim_id"],
                    dataset=dataset,
                    evidence=json.dumps(evidence),
                )
            )
        labels = read(directory / "evals" / labels_path)
        db.execute(schema.evaluation_sources.insert(), sources)
        db.execute(
            schema.answer_keys.insert(),
            [
                dict(
                    claim_id=row["claim_id"],
                    dataset=dataset,
                    outcome=row["decision"],
                    cents=int(Decimal(str(row["payout"])) * 100),
                    tiny=int(row["tiny"]),
                )
                for row in labels
            ],
        )


def seed_references(db: Connection, directory: Path) -> None:
    if db.scalar(select(schema.answer_references.c.claim_id).limit(1)) is not None:
        return
    for dataset, (_, labels_path) in SETS.items():
        path = directory / "evals" / labels_path
        if path.exists():
            db.execute(
                schema.answer_references.insert(),
                [
                    dict(
                        claim_id=row["claim_id"],
                        dataset=dataset,
                        reason=row["reason"],
                        reference=row["reference"],
                    )
                    for row in read(path)
                ],
            )


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def copies(db: Connection, run_id: str, dataset: str, tiny: bool) -> list[str]:
    sources = db.execute(
        text("""
        SELECT s.claim_id, s.evidence
        FROM evaluation_sources s JOIN evaluation_answer_keys a
        USING (claim_id, dataset)
        WHERE s.dataset=:dataset AND (a.tiny=1 OR NOT :tiny)
    """),
        {"dataset": dataset, "tiny": tiny},
    ).mappings()
    ordered = sorted(
        ((json.loads(row["evidence"]), row["claim_id"]) for row in sources),
        key=lambda pair: (pair[0]["submitted_on"], pair[1]),
    )
    if not ordered:
        raise HTTPException(409, "Seed the evaluation datasets first.")
    mapping, records = [], []
    for evidence, source_id in ordered:
        claim_id = "EVAL-" + str(uuid4())
        evidence["claim_id"] = claim_id
        mapping.append(dict(claim_id=claim_id, source_id=source_id, run_id=run_id))
        records.append(dict(id=claim_id, evidence=json.dumps(evidence)))
    db.execute(schema.claims.insert(), records)
    db.execute(schema.evaluation_copies.insert(), mapping)
    return [row["id"] for row in records]


def is_copy(db: Connection, claim_id: str) -> bool:
    copies = schema.evaluation_copies
    return (
        db.scalar(select(copies.c.claim_id).where(copies.c.claim_id == claim_id))
        is not None
    )


def mistake_cents(outcome: str, cents: int, expected: str, expected_cents: int) -> int:
    if outcome == expected:
        return abs(cents - expected_cents) if outcome == "approve" else 0
    return {"decline": 150_000, "approve": cents, "refer": 5_000}[outcome]


def compare(claim: dict, label: dict) -> dict:
    outcome = claim["outcome"] or "refer"
    cents = claim["cents"] or 0
    expected, expected_cents = label["outcome"], label["cents"]
    grade = json.loads(label["grade"]) if label.get("grade") else judge.empty()
    if grade.get("same_grounds") is not None:
        grade.setdefault("judge_model", "typesafe/jev-1.13")
    return {
        **claim,
        "source_id": label["source_id"],
        "handler_outcome": expected,
        "handler_reason": label.get("reason"),
        "handler_reference": label.get("reference"),
        **grade,
        "handler_payout": expected_cents / 100,
        "agent_outcome": outcome,
        "payout": cents / 100,
        "decision_match": outcome == expected,
        "match": outcome == expected
        and abs(cents - expected_cents) <= PAYOUT_TOLERANCE_CENTS,
        "mistake_cost": mistake_cents(outcome, cents, expected, expected_cents) / 100,
    }


def regrade_records(db: Connection, run_id: str) -> dict:
    value = db.scalar(
        select(schema.regrades.c.value).where(schema.regrades.c.run_id == run_id)
    )
    if value is None:
        return {}
    record = json.loads(value)
    if "checks" in record:
        return record["checks"]
    return {record["model"]: record}


def score(db: Connection, run: dict) -> dict:
    labels = db.execute(
        text("""
        SELECT e.claim_id, e.source_id, a.outcome, a.cents, r.reason, r.reference,
            g.value AS grade
        FROM evaluation_copies e JOIN evaluation_answer_keys a
        ON a.claim_id=e.source_id AND a.dataset=:dataset
        LEFT JOIN evaluation_answer_references r
            ON r.claim_id=e.source_id AND r.dataset=:dataset
        LEFT JOIN evaluation_grades g ON g.claim_id=e.claim_id
        WHERE e.run_id=:run_id
    """),
        {"dataset": run["dataset"], "run_id": run["id"]},
    ).mappings()
    by_id = {row["claim_id"]: dict(row) for row in labels}
    items = [compare(item, by_id[item["claim_id"]]) for item in run["items"]]
    original_judge_cost = sum(item["judge_cost"] for item in items)
    regrades = regrade_records(db, run["id"]) if run["status"] == "finished" else {}
    regrade = regrades.get(judge.model_name())
    if regrade and regrade["complete"]:
        items = [item | regrade["grades"][item["claim_id"]] for item in items]
    regrade_cost = sum(float(record["cost"]) for record in regrades.values())
    judge_models = sorted(
        {item["judge_model"] for item in items if item.get("judge_model")}
    )
    size = len(items) or 1
    grades = [item["grade"] for item in items if item["grade"] is not None]
    scores = {
        "grade": sum(grades) / len(grades) if grades else None,
        "decision_accuracy": sum(item["decision_match"] for item in items) / size,
        "accuracy": sum(item["match"] for item in items) / size,
        "cost_of_mistakes": sum(item["mistake_cost"] for item in items),
        "straight_through": sum(item["agent_outcome"] != "refer" for item in items)
        / size,
        "cost_per_claim": run["cost"] / size,
        "seconds_per_claim": run["claim_seconds"] / size,
    }
    return {
        **run,
        "items": items,
        "scores": scores,
        "judge_cost": original_judge_cost + regrade_cost,
        "regrade_cost": regrade_cost,
        "judge_models": judge_models,
    }

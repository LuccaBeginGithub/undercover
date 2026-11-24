"""Give the improver feedback from the evaluation set and aggregate held-out scores."""

from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import Connection, func, select

from agent.model_choice import select_model
from backend import configuration, round_store, runs, schema, version_scores


def status(db: Connection, record: dict) -> dict:
    baseline = record["baseline"]
    evaluation = version_scores.evaluations(db, baseline, "evaluation")
    held = version_scores.evaluations(db, baseline, "held_out")
    return {
        **round_store.present(db, record),
        "configuration": configuration.version(db, schema.config_versions, baseline),
        "recipe": configuration.version(
            db, schema.recipe_versions, record["recipe_version"]
        )["recipe"],
        "baseline_runs": {"evaluation": len(evaluation), "held_out": len(held)},
    }


def feedback(db: Connection, record: dict) -> dict:
    result = status(db, record)
    runs = version_scores.evaluations(db, record["baseline"], "evaluation")
    items = runs[0]["items"] if runs else []
    wrong = [row for row in items if not row["match"]]
    weakest = sorted(
        (row for row in items if row["match"]),
        key=lambda row: row["grade"] if row["grade"] is not None else 4,
    )[:5]
    history = [
        {
            key: row[key]
            for key in ("id", "status", "candidate", "verdict", "verdict_reason")
        }
        for row in round_store.history(db)
        if row["id"] != record["id"]
    ]
    return {
        "configuration": result["configuration"],
        "evaluation_scores": version_scores.average(runs),
        "held_out_scores": version_scores.average(
            version_scores.evaluations(db, record["baseline"], "held_out")
        ),
        "wrong_claims": wrong,
        "weakest_correct_claims": weakest,
        "earlier_rounds": history,
        "settings": result["settings"],
        "budget_left": max(0, result["settings"]["budget"] - result["cost"]),
        "models": result["models"],
        "rule": "Meet both objectives, improve beyond noise in one measure, and "
        "stay within all tolerances.",
    }


def estimate(db: Connection, record: dict, version: int, dataset: str) -> Decimal:
    if version not in (record["baseline"], record["candidate"]):
        raise HTTPException(422, "The version is outside this round.")
    model = select_model()
    table = schema.runs
    prior = db.execute(
        select(table).where(table.c.dataset != "queue", table.c.status == "finished")
    ).mappings()
    per_model: dict[str, Decimal] = {}
    for row in prior:
        result = runs.evaluation_result(db, dict(row), include_items=True)
        claims = result["items"]
        if not claims:
            continue
        per_claim = Decimal(str((result["cost"] + result["judge_cost"]) / len(claims)))
        per_model[row["model"]] = max(
            per_model.get(row["model"], Decimal(0)), per_claim
        )
    prices = record["models"]
    if model in per_model:
        cost = per_model[model]
    else:
        target = prices.get(model, {})
        source_model = record.get("baseline_model", configuration.current(db)["model"])
        source = prices.get(source_model, {})
        ratios = [
            Decimal(str(target[key])) / Decimal(str(source[key]))
            for key in ("input_price", "output_price")
            if target.get(key) is not None and source.get(key)
        ]
        cost = per_model.get(source_model, Decimal("0.003")) * max(
            ratios, default=Decimal(1)
        )
    count = db.scalar(
        select(func.count())
        .select_from(schema.answer_keys)
        .where(schema.answer_keys.c.dataset == dataset)
    )
    return cost * (count or 0)

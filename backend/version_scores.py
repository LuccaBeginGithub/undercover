"""Compare finished whole-set evaluations belonging to improvement rounds."""

from decimal import Decimal
from statistics import mean

from sqlalchemy import Connection, func, select

from backend import runs, schema

HIGHER = ("accuracy", "grade")
LOWER = ("cost_per_claim", "seconds_per_claim")


def full_version_runs(version: int):
    table = schema.runs
    binding = schema.run_versions
    return (
        select(table)
        .join(binding)
        .where(
            binding.c.version == version,
            binding.c.round_id.is_not(None),
            table.c.status == "finished",
            table.c.tiny == 0,
        )
    )


def counts(db: Connection, version: int) -> dict[str, int]:
    full = full_version_runs(version).subquery()
    rows = db.execute(select(full.c.dataset, func.count()).group_by(full.c.dataset))
    return dict((dataset, count) for dataset, count in rows)


def evaluations(db: Connection, version: int, dataset: str) -> list[dict]:
    table = schema.runs
    rows = db.execute(
        full_version_runs(version)
        .where(table.c.dataset == dataset)
        .order_by(table.c.started_at.desc(), table.c.id)
    ).mappings()
    return [runs.evaluation_result(db, dict(row), include_items=True) for row in rows]


def average(results: list[dict]) -> dict:
    if not results:
        return {}
    return {
        key: mean(values)
        if (
            values := [
                run["scores"][key] for run in results if run["scores"][key] is not None
            ]
        )
        else None
        for key in results[0]["scores"]
    }


def compare(
    candidate: list[dict], baseline: list[dict], settings: dict
) -> tuple[str, str]:
    judges = {
        model
        for result in baseline + candidate
        for model in result.get("judge_models", [])
    }
    if len(judges) > 1:
        return "rolled_back", "Held-out scores used different explanation judges."
    return verdict(average(candidate), average(baseline), settings)


def verdict(new: dict, old: dict, settings: dict) -> tuple[str, str]:
    if any(scores.get("grade") is None for scores in (new, old)):
        return "rolled_back", "A version has no held-out grade."
    missed = [key for key in HIGHER if new[key] < settings["objectives"][key]]
    if missed:
        return "rolled_back", "Missed objectives for " + ", ".join(missed) + "."
    keys = HIGHER + LOWER
    previous = {key: Decimal(str(old[key])) for key in keys}
    proposed = {key: Decimal(str(new[key])) for key in keys}
    differences = {key: proposed[key] - previous[key] for key in HIGHER}
    differences.update({key: previous[key] - proposed[key] for key in LOWER})
    scales = {key: Decimal(1) for key in HIGHER} | {key: previous[key] for key in LOWER}
    worse = [
        key
        for key in keys
        if differences[key] < -Decimal(str(settings["tolerance"][key])) * scales[key]
    ]
    better = [
        key
        for key in keys
        if differences[key] > Decimal(str(settings["noise"][key])) * scales[key]
    ]
    if worse:
        return "rolled_back", ", ".join(worse) + " fell outside tolerance."
    if better:
        return "kept", ", ".join(better) + " improved beyond noise."
    return "rolled_back", "No measure improved beyond noise."

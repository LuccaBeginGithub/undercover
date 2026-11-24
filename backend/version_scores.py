"""Compare finished whole-set evaluations belonging to improvement rounds."""

from statistics import mean

from sqlalchemy import Connection, select

from backend import runs, schema

HIGHER = ("accuracy", "grade")
LOWER = ("cost_per_claim", "seconds_per_claim")


def evaluations(db: Connection, version: int, dataset: str) -> list[dict]:
    table = schema.runs
    binding = schema.run_versions
    rows = db.execute(
        select(table)
        .join(binding)
        .where(
            binding.c.version == version,
            binding.c.round_id.is_not(None),
            table.c.dataset == dataset,
            table.c.status == "finished",
            table.c.tiny == 0,
        )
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


def verdict(new: dict, old: dict, settings: dict) -> tuple[str, str]:
    if any(scores.get("grade") is None for scores in (new, old)):
        return "rolled_back", "A version has no held-out grade."
    missed = [key for key in HIGHER if new[key] < settings["objectives"][key]]
    if missed:
        return "rolled_back", "Missed objectives for " + ", ".join(missed) + "."
    differences = {key: new[key] - old[key] for key in HIGHER}
    differences.update({key: old[key] - new[key] for key in LOWER})
    scales = {key: 1 for key in HIGHER} | {key: old[key] for key in LOWER}
    worse = [
        key
        for key in differences
        if differences[key] < -settings["tolerance"][key] * scales[key]
    ]
    better = [
        key
        for key in differences
        if differences[key] > settings["noise"][key] * scales[key]
    ]
    if worse:
        return "rolled_back", ", ".join(worse) + " fell outside tolerance."
    if better:
        return "kept", ", ".join(better) + " improved beyond noise."
    return "rolled_back", "No measure improved beyond noise."

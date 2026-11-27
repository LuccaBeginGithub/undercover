"""Persist and serve claim configuration versions and platform settings."""

import json
from difflib import unified_diff
from pathlib import Path
from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Table, func, select

from backend import references, schema, store
from undercover_core.model_choice import DEFAULT_MODEL, free_model, select_model

FILES = Path(__file__).resolve().parent
Nonnegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
TOOL_GUIDANCE = """Use get_claim, get_policy and get_claim_history for this review.
Find reference sections with search_documents and read_section. Use lookup_term,
describe_fields, get_plan, get_claim_rules and search_reference_data as needed.
An approval must match the most recent calculate_payout result. The backend
attaches the calculation. When search_memory is available, treat its notes as
background. Use get_claim_history to apply the manual's repeat-claim rule."""


class Measures(BaseModel):
    accuracy: Nonnegative
    grade: Nonnegative
    cost_per_claim: Nonnegative
    seconds_per_claim: Nonnegative


class Objectives(BaseModel):
    accuracy: Annotated[float, Field(ge=0, le=1)]
    grade: Annotated[float, Field(ge=0, le=3)]


class Settings(BaseModel):
    approval_limit_cents: Annotated[int, Field(ge=0, le=99_999_999_999_999)]
    objectives: Objectives
    noise: Measures
    tolerance: Measures
    budget: Nonnegative
    concurrency: Annotated[int, Field(ge=1, le=25)]


def put_setting(db: Connection, key: str, value: object) -> None:
    table = schema.settings
    if not db.execute(
        table.update().where(table.c.key == key).values(value=json.dumps(value))
    ).rowcount:
        db.execute(table.insert().values(key=key, value=json.dumps(value)))


def add_version(db: Connection, table: Table, value: dict) -> int:
    number = (db.scalar(select(func.max(table.c.id))) or 0) + 1
    db.execute(table.insert().values(id=number, value=json.dumps(value)))
    return number


def seed(db: Connection, directory: Path) -> None:
    if db.scalar(select(schema.config_versions.c.id).limit(1)) is not None:
        return
    options_path = directory / "improvement.json"
    options = json.loads(
        (
            options_path if options_path.exists() else store.DATA / options_path.name
        ).read_text(encoding="utf-8")
    )
    put_setting(db, "improvement", options)
    initial = {
        "reason": "Initial version",
        "proposed_by": None,
        "approved_by": None,
        "approved_at": None,
        "parent": None,
    }
    for table, value, key in (
        (
            schema.config_versions,
            {
                "instructions": (FILES / "instructions.md").read_text(encoding="utf-8"),
                "model": DEFAULT_MODEL,
                "reasoning_effort": "low",
            },
            "current_config",
        ),
        (
            schema.recipe_versions,
            {"recipe": (FILES / "recipe.md").read_text(encoding="utf-8")},
            "current_recipe",
        ),
    ):
        db.execute(table.insert().values(id=1, value=json.dumps(initial | value)))
        put_setting(db, key, 1)


def version(db: Connection, table: Table, number: int) -> dict:
    value = db.scalar(select(table.c.value).where(table.c.id == number))
    if value is None:
        raise HTTPException(404, "Version not found.")
    return {"id": number, **json.loads(value)}


def current(db: Connection) -> dict:
    return version(db, schema.config_versions, store.setting(db, "current_config"))


def for_run(db: Connection, run_id: str | None) -> dict:
    table = schema.run_versions
    number = db.scalar(select(table.c.version).where(table.c.run_id == run_id))
    record = version(db, schema.config_versions, number) if number else current(db)
    return {
        **record,
        "instructions": references.with_documents(
            db, f"{record['instructions'].strip()}\n\n{TOOL_GUIDANCE}"
        ),
    }


def diff(before: str, after: str) -> str:
    return "\n".join(unified_diff(before.splitlines(), after.splitlines(), lineterm=""))


def history(db: Connection, table: Table, field: str) -> list[dict]:
    rows = db.execute(select(table).order_by(table.c.id.desc())).all()
    values = {row.id: {"id": row.id, **json.loads(row.value)} for row in rows}
    for item in values.values():
        parent = values.get(item["parent"])
        item["diff"] = diff(parent[field], item[field]) if parent else ""
    return list(values.values())


def allowed_models() -> dict:
    name = select_model()
    models = json.loads((store.DATA / "models.json").read_text(encoding="utf-8"))
    fallback_price = 0 if free_model(name) else None
    return {
        name: models.get(
            name,
            {
                "reasoning_efforts": ["default"],
                "input_price": fallback_price,
                "output_price": fallback_price,
            },
        )
    }


def options(db: Connection) -> dict:
    return {
        **store.setting(db, "improvement"),
        "approval_limit_cents": store.setting(db, "limit_cents"),
    }

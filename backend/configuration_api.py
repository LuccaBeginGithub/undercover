"""Dashboard settings and configuration routes."""

import json

from fastapi import APIRouter, Depends
from sqlalchemy import select

from backend import configuration, schema, store, version_scores
from backend.auth import Senior, SignedIn
from undercover_core.service_auth import require_agent

router = APIRouter(prefix="/api")


@router.get("/configuration", operation_id="list_configuration_versions")
def read_configuration(_handler: SignedIn) -> dict:
    """List configuration versions and their differences."""
    with store.database() as db:
        versions = configuration.history(db, schema.config_versions, "instructions")
        for item in versions:
            scores = version_scores.evaluations(db, item["id"], "held_out")
            item["held_out"] = version_scores.average(scores)
        return {"current": configuration.current(db)["id"], "versions": versions}


@router.get(
    "/agent/configuration",
    operation_id="read_current_agent_configuration",
    dependencies=[Depends(require_agent)],
)
def agent_configuration() -> dict:
    """Read the claim agent's current runtime configuration."""
    with store.database() as db:
        value = configuration.for_run(db, None)
    return {
        key: value[key] for key in ("id", "instructions", "model", "reasoning_effort")
    }


@router.get("/settings", operation_id="read_improvement_settings")
def settings(_handler: SignedIn) -> dict:
    """Read the platform settings and model prices."""
    with store.database() as db:
        audit = schema.settings_audit
        last = (
            db.execute(
                select(audit.c.handler_id, audit.c.changed_at)
                .order_by(audit.c.id.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
        return {
            "values": configuration.options(db),
            "models": configuration.allowed_models(),
            "last_change": dict(last) if last else None,
        }


@router.put("/settings", operation_id="change_improvement_settings")
def change_settings(values: configuration.Settings, handler: Senior) -> dict:
    """Save new settings and record who changed them."""
    data = values.model_dump()
    with store.database(write=True) as db:
        configuration.put_setting(db, "limit_cents", data["approval_limit_cents"])
        configuration.put_setting(
            db, "improvement", values.model_dump(exclude={"approval_limit_cents"})
        )
        db.execute(
            schema.settings_audit.insert().values(
                value=json.dumps(data),
                handler_id=handler.handler_id,
                changed_at=store.utc_now(),
            )
        )
    return data

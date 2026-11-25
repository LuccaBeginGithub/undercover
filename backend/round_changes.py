"""Validate improvement proposals and apply approved changes."""

from fastapi import HTTPException
from sqlalchemy import Connection

from backend import configuration, round_store, schema, store, version_scores

HELD_OUT_RUNS = 2


def proposal(db: Connection, record: dict, kind: str, args: dict) -> dict:
    if kind == "change":
        if record["candidate"] is not None:
            raise HTTPException(409, "This round already has a candidate.")
        model = record["models"].get(args["model"])
        if not model or args["reasoning_effort"] not in model["reasoning_efforts"]:
            raise HTTPException(
                422, "Choose a model and reasoning effort from the allowed list."
            )
        previous = configuration.version(db, schema.config_versions, record["baseline"])
        field = "instructions"
    else:
        previous = configuration.version(
            db, schema.recipe_versions, record["recipe_version"]
        )
        field = "recipe"
    return {
        "kind": kind,
        "args": args,
        "diff": configuration.diff(previous[field], args[field]),
        "previous_model": previous.get("model"),
        "previous_effort": previous.get("reasoning_effort"),
    }


def resolve(
    db: Connection, record: dict, approved: bool, reason: str, handler_id: str
) -> dict:
    pending = record["proposal"]
    if record["status"] not in round_store.WAITING or not pending:
        raise HTTPException(409, "This round has no proposal waiting for a decision.")
    audit = {
        **pending,
        "approved": approved,
        "review_reason": reason,
        "handler_id": handler_id,
        "at": store.utc_now(),
    }
    record["reviews"].append(audit)
    record.update(status="working", proposal=None)
    if approved:
        change = pending["kind"] == "change"
        table = schema.config_versions if change else schema.recipe_versions
        parent = record["baseline" if change else "recipe_version"]
        version = configuration.add_version(
            db,
            table,
            {
                **pending["args"],
                "parent": parent,
                "approved_by": handler_id,
                "approved_at": audit["at"],
                "proposed_by": record["id"],
            },
        )
        if change:
            record["candidate"] = version
        else:
            configuration.put_setting(db, "current_recipe", version)
    return round_store.save(db, record)


def decide(db: Connection, record: dict, complete: bool) -> dict:
    if record["verdict"] is not None or record["candidate"] is None:
        return record
    before, after = (
        version_scores.evaluations(db, version, "held_out")
        for version in (record["baseline"], record["candidate"])
    )
    old, new = version_scores.average(before), version_scores.average(after)
    if (
        complete
        and len(after) >= HELD_OUT_RUNS
        and version_scores.evaluations(db, record["candidate"], "evaluation")
    ):
        verdict, reason = version_scores.compare(after, before, record["settings"])
    else:
        verdict, reason = "rolled_back", "The required evaluations did not finish."
    if verdict == "kept":
        configuration.put_setting(db, "current_config", record["candidate"])
    record.update(
        before=old, after=new, verdict=verdict, verdict_reason=reason, status="verdict"
    )
    return round_store.save(db, record)

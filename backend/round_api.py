"""Expose handler actions and the improver's own round operations."""

from decimal import Decimal
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend import (
    agent_client,
    configuration,
    round_changes,
    round_results,
    round_store,
    schema,
    store,
    version_scores,
)
from backend.auth import Senior, SignedIn
from undercover_core.model_choice import free_model, select_model
from undercover_core.service_auth import require_agent

router = APIRouter(prefix="/api")
internal = APIRouter(prefix="/api/improver", dependencies=[Depends(require_agent)])
MODEL_CALL_LIMIT = 30


class Review(BaseModel):
    approved: bool
    reason: str


class Progress(BaseModel):
    status: Literal["baseline", "working", "evaluating", "finished"]
    progress: int = Field(ge=0, le=3)


class Change(BaseModel):
    instructions: str = Field(min_length=1)
    model: str
    reasoning_effort: str
    reason: str = Field(min_length=1)


class Recipe(BaseModel):
    recipe: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class Actor(BaseModel):
    handler_id: str


class Resolve(Actor, Review):
    pass


class Verdict(BaseModel):
    complete: bool


class Cost(BaseModel):
    cost: Decimal = Field(ge=0)


def forward(path: str, payload: dict) -> dict:
    try:
        response = agent_client.post(f"/improvement{path}", payload, timeout=20)
    except httpx.TimeoutException as exc:
        raise HTTPException(
            504,
            "The agent did not confirm the action. Check the round before retrying.",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            503, "The agent service is unavailable. Try again."
        ) from exc
    if response.is_error:
        raise HTTPException(
            response.status_code, response.json().get("detail", "Round action failed.")
        )
    return response.json()


@router.get("/improvement", operation_id="read_improvement")
def improvement(_handler: SignedIn) -> dict:
    """Read round history and recipe versions."""
    with store.database() as db:
        return {
            "rounds": round_store.present_many(db, round_store.history(db)),
            "recipes": configuration.history(db, schema.recipe_versions, "recipe"),
            "enabled": not free_model(select_model()),
        }


@router.get("/improvement/overview", operation_id="read_improvement_overview")
def overview(_handler: SignedIn) -> dict:
    """Read the current configuration and the open round."""
    with store.database() as db:
        current = configuration.current(db)
        active = round_store.active(db)
        round_view = round_store.present(db, active) if active else None
    return {
        "current": current,
        "round": round_view,
        "enabled": not free_model(select_model()),
    }


@router.get("/improvement/history", operation_id="read_improvement_history")
def history(_handler: SignedIn) -> dict:
    """Read configuration versions with scores and completed rounds."""
    with store.database() as db:
        versions = configuration.history(db, schema.config_versions, "instructions")
        scores = version_scores.held_out_history(db)
        records = [
            row
            for row in round_store.history(db)
            if row["status"] in round_store.TERMINAL
        ]
        rounds = round_store.present_many(db, records)
    return {
        "versions": [
            item | {"held_out": scores.get(item["id"], {})} for item in versions
        ],
        "rounds": rounds,
    }


@router.get("/improvement/recipes", operation_id="read_improvement_recipes")
def recipes(_handler: SignedIn) -> dict:
    """Read the current improver recipe and its version history."""
    with store.database() as db:
        return {
            "current": store.setting(db, "current_recipe"),
            "versions": configuration.history(db, schema.recipe_versions, "recipe"),
        }


@router.post("/improvement", operation_id="start_improvement", status_code=202)
def start(handler: Senior) -> dict:
    """Start a new round as the signed-in senior handler."""
    if free_model(select_model()):
        raise HTTPException(
            409, "Improvement rounds require a model and judge with grading enabled."
        )
    return forward("", {"handler_id": handler.handler_id})


@router.post(
    "/improvement/{round_id}/review", operation_id="review_improvement_proposal"
)
def review(round_id: str, action: Review, handler: Senior) -> dict:
    """Forward a handler's proposal decision to the agent service."""
    if not action.approved and not action.reason.strip():
        raise HTTPException(422, "Give a reason for rejecting this proposal.")
    return forward(
        f"/{round_id}/review", {**action.model_dump(), "handler_id": handler.handler_id}
    )


@router.post(
    "/improvement/{round_id}/resume", operation_id="resume_improvement", status_code=202
)
def resume(round_id: str, handler: Senior) -> dict:
    """Resume a saved evaluation call that timed out before dispatch."""
    return forward(f"/{round_id}/resume", {"handler_id": handler.handler_id})


@internal.post("/{round_id}/resume", operation_id="reopen_improvement")
def reopen(round_id: str, actor: Actor) -> dict:
    """Reopen an approved round whose candidate evaluation never started."""
    with store.database(write=True) as db:
        round_store.reopen_before_evaluation(db, round_id, actor.handler_id)
    return {"id": round_id}


@router.post("/improvement/{round_id}/stop", operation_id="stop_improvement")
def stop(round_id: str, handler: Senior) -> dict:
    """Stop a round and prevent it from recording further work."""
    with store.database(write=True) as db:
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        record.update(status="stopped", stop_reason=f"Stopped by {handler.name}.")
        return round_store.save(db, record)


@internal.post("/{round_id}/open", operation_id="register_improvement")
def register(round_id: str, actor: Actor) -> dict:
    """Record a newly accepted round with the current settings."""
    with store.database(write=True) as db:
        return round_store.open_round(db, round_id, actor.handler_id)


@internal.get("/{round_id}/status", operation_id="read_improver_status")
def status(round_id: str) -> dict:
    """Read the round state required to continue work."""
    with store.database() as db:
        return round_results.status(db, round_store.read(db, round_id))


@internal.get("/{round_id}/results", operation_id="read_improver_results")
def results(round_id: str) -> dict:
    """Read allowed evaluation feedback and held-out scores."""
    with store.database() as db:
        return round_results.feedback(db, round_store.read(db, round_id))


@internal.put("/{round_id}/progress", operation_id="save_improver_progress")
def progress(round_id: str, change: Progress) -> dict:
    """Record the current stage and evaluation count."""
    with store.database(write=True) as db:
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        return round_store.save(db, record | change.model_dump())


def save_proposal(round_id: str, kind: str, args: dict, *, publish: bool) -> dict:
    with store.database(write=publish) as db:
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        proposed = round_changes.proposal(db, record, kind, args)
        if publish:
            round_store.save(
                db, record | {"status": f"waiting_{kind}", "proposal": proposed}
            )
        return proposed


@internal.post("/{round_id}/validate-change", operation_id="validate_improver_change")
def validate_change(round_id: str, change: Change) -> dict:
    """Check that a configuration proposal is allowed."""
    return save_proposal(round_id, "change", change.model_dump(), publish=False)


@internal.post("/{round_id}/change", operation_id="publish_improver_change")
def publish_change(round_id: str, change: Change) -> dict:
    """Record a configuration proposal waiting for review."""
    return save_proposal(round_id, "change", change.model_dump(), publish=True)


@internal.post("/{round_id}/recipe", operation_id="publish_improver_recipe")
def publish_recipe(round_id: str, recipe: Recipe) -> dict:
    """Record a recipe proposal waiting for review."""
    return save_proposal(round_id, "recipe", recipe.model_dump(), publish=True)


@internal.post("/{round_id}/resolve", operation_id="resolve_improver_proposal")
def resolve(round_id: str, action: Resolve) -> dict:
    """Record the handler decision before resuming the improver."""
    with store.database(write=True) as db:
        return round_changes.resolve(
            db,
            round_store.read(db, round_id),
            action.approved,
            action.reason,
            action.handler_id,
        )


@internal.post("/{round_id}/verdict", operation_id="decide_improver_version")
def verdict(round_id: str, outcome: Verdict) -> dict:
    """Keep or roll back the candidate using its saved results."""
    with store.database(write=True) as db:
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        return round_changes.decide(db, record, outcome.complete)


@internal.post("/{round_id}/reserve-call", operation_id="reserve_improver_model_call")
def reserve_call(round_id: str) -> dict:
    """Reserve a model call while the round has budget."""
    with store.database(write=True) as db:
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        if record["model_calls"] >= MODEL_CALL_LIMIT or round_store.spent(
            db, record
        ) >= Decimal(str(record["settings"]["budget"])):
            raise HTTPException(
                409, "The round has reached its model call or spending limit."
            )
        record["model_calls"] += 1
        return round_store.save(db, record)


@internal.post("/{round_id}/cost", operation_id="record_improver_model_cost")
def record_cost(round_id: str, cost: Cost) -> dict:
    """Record the provider charge for an improver model call."""
    with store.database(write=True) as db:
        record = round_store.read(db, round_id)
        record["model_cost"] = str(Decimal(record["model_cost"]) + cost.cost)
        return round_store.save(db, record)


@internal.post("/recover", operation_id="recover_improvement_rounds")
def recover() -> dict:
    """Stop interrupted work while preserving rounds waiting for review."""
    with store.database(write=True) as db:
        for record in round_store.history(db):
            if record["status"] not in round_store.TERMINAL | round_store.WAITING:
                round_store.save(
                    db,
                    record
                    | {"status": "stopped", "stop_reason": "Agent service restarted."},
                )
    return {"ok": True}


@internal.post("/{round_id}/fail", operation_id="fail_improvement_round")
def fail(round_id: str) -> dict:
    """Stop a round after the service could not complete its work."""
    with store.database(write=True) as db:
        record = round_store.read(db, round_id)
        if record["status"] not in round_store.TERMINAL:
            round_store.save(
                db,
                record
                | {
                    "status": "stopped",
                    "stop_reason": round_store.TECHNICAL_STOP,
                },
            )
    return {"ok": True}


class EvaluationBudget(BaseModel):
    version: int
    dataset: Literal["evaluation", "held_out"]


@internal.post("/{round_id}/check-budget", operation_id="check_round_evaluation_budget")
def check_budget(round_id: str, candidate: EvaluationBudget) -> dict:
    """Refuse evaluations estimated to exceed the round's remaining funds."""
    with store.database() as db:
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        estimate = round_results.estimate(
            db, record, candidate.version, candidate.dataset
        )
        remaining = Decimal(str(record["settings"]["budget"])) - round_store.spent(
            db, record
        )
        if remaining <= 0 or estimate > remaining:
            raise HTTPException(
                409,
                f"Estimated evaluation cost: ${estimate:.4f}. "
                f"Remaining budget: ${remaining:.4f}.",
            )
        return {"estimate": float(estimate)}

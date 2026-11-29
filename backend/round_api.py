"""Expose handler actions and the improver's own round operations."""

from decimal import Decimal
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend import (
    configuration,
    round_changes,
    round_results,
    round_store,
    runtime_schedule,
    schema,
    store,
    version_scores,
)
from backend.auth import Senior, SignedIn
from undercover_core.contracts import Review
from undercover_core.model_choice import free_model, select_model
from undercover_core.service_auth import require_agent
from undercover_core.work_identity import current_work

router = APIRouter(prefix="/api")
internal = APIRouter(prefix="/api/improver", dependencies=[Depends(require_agent)])
MODEL_CALL_LIMIT = 30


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


class Verdict(BaseModel):
    complete: bool


class Cost(BaseModel):
    cost: Decimal = Field(ge=0)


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
        approval_limit_cents = store.setting(db, "limit_cents")
    return {
        "current": current,
        "round": round_view,
        "enabled": not free_model(select_model()),
        "approval_limit_cents": approval_limit_cents,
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
    round_id = str(uuid4())
    with store.database(write=True) as db:
        runtime_schedule.reached_gate(db)
        round_store.open_round(db, round_id, handler.handler_id)
        task = runtime_schedule.reserve(
            db, round_id, "round", "work_round", handler.handler_id
        )
    return schedule_round(round_id, task, "work_round")


def schedule_round(round_id: str, task: str, operation: str, **fields: str) -> dict:
    return runtime_schedule.deliver(
        {"operation": operation, "round_id": round_id, **fields}, round_id, task
    )


@router.post(
    "/improvement/{round_id}/review", operation_id="review_improvement_proposal"
)
def review(round_id: str, action: Review, handler: Senior) -> dict:
    """Save the signed-in handler's proposal review and schedule the round."""
    if not action.approved and not action.reason.strip():
        raise HTTPException(422, "Give a reason for rejecting this proposal.")
    with store.database(write=True) as db:
        runtime_schedule.reached_gate(db)
        record = round_store.read(db, round_id)
        proposal = record["proposal"]
        if record["status"] not in round_store.WAITING or not proposal:
            raise HTTPException(
                409, "This round has no proposal waiting for a decision."
            )
        proposal_id = proposal.get("id") or str(uuid4())
        pending = {
            "previous": record,
            "proposal_id": proposal_id,
            "review": action.model_dump(),
            "handler_id": handler.handler_id,
        }
        round_store.save(db, record | {"status": "working", "pending_work": pending})
        task = runtime_schedule.reserve(
            db, round_id, "round", "carry_round_on", handler.handler_id
        )
    return schedule_round(round_id, task, "carry_round_on", proposal_id=proposal_id)


@router.post(
    "/improvement/{round_id}/resume", operation_id="resume_improvement", status_code=202
)
def resume(round_id: str, handler: Senior) -> dict:
    """Resume a saved evaluation call that timed out before dispatch."""
    with store.database(write=True) as db:
        runtime_schedule.reached_gate(db)
        previous = round_store.read(db, round_id)
        round_store.reopen_before_evaluation(db, round_id, handler.handler_id)
        record = round_store.read(db, round_id)
        round_store.save(db, record | {"pending_work": {"previous": previous}})
        task = runtime_schedule.reserve(
            db, round_id, "round", "recover_round", handler.handler_id
        )
    return schedule_round(round_id, task, "recover_round")


class RoundAcceptance(BaseModel):
    operation: Literal["work_round", "carry_round_on", "recover_round"]
    proposal_id: str | None


@internal.post("/{round_id}/accept", operation_id="accept_round_assignment")
def accept_round(round_id: str, request: RoundAcceptance) -> dict:
    """Reserve a saved round assignment and return its recorded handler review."""
    with store.database(write=True) as db:
        task = runtime_schedule.accept(db, round_id, request.operation)
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        pending = record.pop("pending_work", None)
        answer = None
        if request.operation == "carry_round_on":
            if not pending or pending["proposal_id"] != request.proposal_id:
                raise HTTPException(409, "This proposal has no saved review.")
            answer = pending["review"]
            round_changes.resolve(
                db,
                pending["previous"],
                answer["approved"],
                answer["reason"],
                pending["handler_id"],
            )
        elif pending:
            round_store.save(db, record)
    return {"execution_id": task["id"], "review": answer}


@router.post("/improvement/{round_id}/stop", operation_id="stop_improvement")
def stop(round_id: str, handler: Senior) -> dict:
    """Stop a round and its running evaluation as a senior handler."""
    with store.database(write=True) as db:
        task = runtime_schedule.execution(db, lock=True)
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        saved = runtime_schedule.stop_round(db, record, f"Stopped by {handler.name}.")
        if task and task["target_id"] == round_id:
            runtime_schedule.release(db, task["id"])
        return saved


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
        runtime_schedule.guard_managed(db, current_work().execution, round_id)
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        saved = round_store.save(db, record | change.model_dump())
        if change.status == "finished":
            release_round(db, round_id)
        return saved


def release_round(db, round_id: str) -> None:
    if receipt := current_work().execution:
        runtime_schedule.guard_managed(db, receipt, round_id)
        runtime_schedule.release(db, receipt)


def save_proposal(round_id: str, kind: str, args: dict, *, publish: bool) -> dict:
    with store.database(write=publish) as db:
        if publish:
            runtime_schedule.guard_managed(db, current_work().execution, round_id)
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        proposed = round_changes.proposal(db, record, kind, args)
        if publish:
            proposed["id"] = str(uuid4())
            round_store.save(
                db, record | {"status": f"waiting_{kind}", "proposal": proposed}
            )
            release_round(db, round_id)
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


@internal.post("/{round_id}/verdict", operation_id="decide_improver_version")
def verdict(round_id: str, outcome: Verdict) -> dict:
    """Keep or roll back the candidate using its saved results."""
    with store.database(write=True) as db:
        runtime_schedule.guard_managed(db, current_work().execution, round_id)
        record = round_store.read(db, round_id)
        round_store.require_open(record)
        return round_changes.decide(db, record, outcome.complete)


@internal.post("/{round_id}/reserve-call", operation_id="reserve_improver_model_call")
def reserve_call(round_id: str) -> dict:
    """Reserve a model call while the round has budget."""
    with store.database(write=True) as db:
        runtime_schedule.guard_managed(db, current_work().execution, round_id)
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
        runtime_schedule.guard_managed(db, current_work().execution, round_id)
        record = round_store.read(db, round_id)
        record["model_cost"] = str(Decimal(record["model_cost"]) + cost.cost)
        return round_store.save(db, record)


@internal.post("/{round_id}/fail", operation_id="fail_improvement_round")
def fail(round_id: str) -> dict:
    """Stop a failed round and its running evaluation."""
    with store.database(write=True) as db:
        task = runtime_schedule.require_owner(db, current_work().execution, round_id)
        runtime_schedule.stop_task(db, task, round_store.TECHNICAL_STOP)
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

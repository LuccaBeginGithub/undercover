"""Serve conversations and tool reads under the handler's identity."""

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import ValidationError

from backend import (
    copilot_actions,
    copilot_client,
    copilot_reads,
    copilot_store,
    runs,
    store,
    worker_client,
)
from backend.auth import SignedIn
from undercover_core.copilot import (
    COPILOT_READS,
    ActionRequest,
    Confirm,
    ModelUsage,
    NewTurn,
    PaymentAudit,
    ReadTool,
    Receipt,
    StepUpdate,
    TurnResult,
    WorkerTurn,
)

router = APIRouter(prefix="/api/copilot")


@router.get("/conversations", operation_id="list_copilot_conversations")
def conversations(handler: SignedIn) -> list[dict]:
    """List this handler's saved conversations."""
    with store.database() as db:
        return copilot_store.list_for(db, handler.handler_id)


@router.post(
    "/conversations", operation_id="create_copilot_conversation", status_code=201
)
def create(handler: SignedIn) -> dict:
    """Start an empty conversation for the signed-in handler."""
    with store.database(write=True, serialized=False) as db:
        return copilot_store.create(db, handler.handler_id)


@router.get(
    "/conversations/{conversation_id}", operation_id="read_copilot_conversation"
)
def conversation(conversation_id: str, handler: SignedIn) -> dict:
    """Read conversation history and recover an expired turn."""
    with store.database(write=True, serialized=False) as db:
        return copilot_store.view(db, conversation_id, handler.handler_id)


@router.post(
    "/conversations/{conversation_id}/turns",
    operation_id="start_copilot_turn",
    status_code=202,
)
def turn(
    conversation_id: str, payload: NewTurn, handler: SignedIn, request: Request
) -> dict:
    """Admit one new message for this handler's conversation."""
    with store.database(write=True, serialized=False) as db:
        record = copilot_store.admit(
            db, conversation_id, handler.handler_id, clean(payload.message, request)
        )
    return notify(record, handler.handler_id, request, "turn")


@router.post(
    "/conversations/{conversation_id}/turns/{turn_id}/confirm",
    operation_id="answer_copilot_confirmation",
    status_code=202,
)
def confirm(
    conversation_id: str,
    turn_id: str,
    payload: Confirm,
    handler: SignedIn,
    request: Request,
) -> dict:
    """Accept the signed-in handler's answer to a saved confirmation."""
    with store.database(write=True, serialized=False) as db:
        copilot_store.owned(db, conversation_id, handler.handler_id, lock=True)
        record = copilot_store.accept_answer(
            db, conversation_id, turn_id, payload.confirmation_id, payload.approved
        )
    return notify(record, handler.handler_id, request, "confirm")


@router.post("/read", operation_id="read_copilot_tool")
def read_tool(request: ReadTool, _handler: SignedIn):
    """Read the signed Copilot tool's narrow application record."""
    if request.name not in COPILOT_READS:
        raise HTTPException(404, "Copilot cannot use that tool.")
    try:
        inputs = COPILOT_READS[request.name].inputs.model_validate(request.inputs)
    except ValidationError as exc:
        raise HTTPException(422, "The Copilot tool inputs are invalid.") from exc
    with store.database() as db:
        return copilot_reads.READS[request.name](db, **inputs.model_dump())


def clean(message: str, request: Request) -> str:
    token = request.headers["Authorization"].split(maxsplit=1)[-1]
    return message.replace(token, "[redacted credential]")


def notify(
    record: dict,
    handler_id: str,
    request: Request,
    operation: Literal["turn", "confirm"],
) -> dict:
    work = WorkerTurn(
        operation=operation,
        conversation_id=record["conversation_id"],
        turn_id=record["id"],
        handler_id=handler_id,
        generation=record["generation"],
    )
    if not copilot_client.notify(work, request.headers["Authorization"]):
        with store.database(write=True, serialized=False) as db:
            copilot_store.owned(db, work.conversation_id, handler_id, lock=True)
            current = copilot_store.get_turn(db, work.conversation_id, work.turn_id)
            if (
                current["status"] == "working"
                and current["generation"] == work.generation
                and not current["accepted_at"]
            ):
                if operation == "confirm":
                    copilot_store.save(db, current, status="waiting", consent=None)
                else:
                    copilot_store.finish(
                        db,
                        current,
                        answer=None,
                        report=None,
                        error="Copilot is unavailable. Try another message.",
                    )
    return {"conversation_id": work.conversation_id, "turn_id": work.turn_id}


worker = APIRouter(
    prefix="/api/copilot/conversations/{conversation_id}/turns/{turn_id}/worker"
)


@worker.post("/accept", operation_id="accept_copilot_turn")
def accept(
    conversation_id: str, turn_id: str, receipt: Receipt, handler: SignedIn
) -> dict:
    """Reserve this worker delivery and read its completed conversation history."""
    with store.database(write=True, serialized=False) as db:
        record = copilot_store.guard(
            db, conversation_id, turn_id, handler.handler_id, receipt.generation
        )
        if record["accepted_at"]:
            raise HTTPException(409, "This Copilot turn has already been accepted.")
        copilot_store.save(db, record, accepted_at=store.utc_now())
        intent = copilot_actions.intent(db, record).view()
        history = [
            {"message": turn["message"], "answer": turn["answer"]}
            for turn in copilot_store.ordered(db, conversation_id)
            if turn["status"] == "done"
        ]
    return {
        key: record[key] for key in ("message", "model", "consent", "calls", "cost")
    } | {"history": history, **intent}


@worker.put("/step", operation_id="save_copilot_step")
def step(
    conversation_id: str, turn_id: str, update: StepUpdate, handler: SignedIn
) -> dict:
    """Store a Copilot tool card as it starts or completes."""
    with store.database(write=True, serialized=False) as db:
        copilot_store.guard(
            db, conversation_id, turn_id, handler.handler_id, update.generation
        )
        copilot_store.write_step(db, turn_id, update.model_dump(exclude={"generation"}))
    return {"saved": True}


@worker.put("/usage", operation_id="save_copilot_usage")
def usage(
    conversation_id: str, turn_id: str, update: ModelUsage, handler: SignedIn
) -> dict:
    """Record the Copilot model calls and provider charges for this turn."""
    with store.database(write=True, serialized=False) as db:
        record = copilot_store.guard(
            db, conversation_id, turn_id, handler.handler_id, update.generation
        )
        if update.calls >= record["calls"]:
            copilot_store.save(db, record, calls=update.calls, cost=str(update.cost))
    return {"saved": True}


@worker.put("/finish", operation_id="finish_copilot_turn")
def finish(
    conversation_id: str, turn_id: str, outcome: TurnResult, handler: SignedIn
) -> dict:
    """Save the final Copilot reply or a short failure message."""
    with store.database(write=True, serialized=False) as db:
        record = copilot_store.guard(
            db, conversation_id, turn_id, handler.handler_id, outcome.generation
        )
        copilot_store.finish(
            db,
            record,
            answer=outcome.answer,
            error=outcome.error,
            report=outcome.report.model_dump() if outcome.report else None,
        )
    return {"saved": True}


@worker.put("/pause", operation_id="pause_copilot_confirmation")
def pause(
    conversation_id: str, turn_id: str, receipt: Receipt, handler: SignedIn
) -> dict:
    """Publish the saved confirmation after the graph has checkpointed its pause."""
    with store.database(write=True, serialized=False) as db:
        record = copilot_store.guard(
            db, conversation_id, turn_id, handler.handler_id, receipt.generation
        )
        if not record["confirmation"] or record["consent"]:
            raise HTTPException(409, "No held payment is ready for confirmation.")
        copilot_store.save(db, record, status="waiting")
    return {"waiting": True}


@worker.post("/action", operation_id="perform_copilot_action")
def action(
    conversation_id: str,
    turn_id: str,
    request: ActionRequest,
    handler: SignedIn,
    tasks: BackgroundTasks,
) -> dict:
    """Execute the explicitly requested action as the signed-in handler."""
    with store.database(
        write=True, serialized=request.name in {"start_dispatch", "start_evaluation"}
    ) as db:
        record = copilot_store.guard(
            db, conversation_id, turn_id, handler.handler_id, request.generation
        )
        result = copilot_actions.perform(db, record, request.name, handler)
    if result.wake_claim:
        tasks.add_task(worker_client.claim_notice, result.wake_claim)
    if result.reservation:
        try:
            runs.deliver_start(result.reservation)
        except HTTPException as exc:
            return result.value | {"delivery": exc.detail}
    return result.value


@router.get("/payment-audit", operation_id="audit_copilot_payments")
def payment_audit(_handler: SignedIn) -> PaymentAudit:
    """Count queue payments over the current limit and their matching sign-offs."""
    with store.database() as db:
        return copilot_reads.payment_audit(db)

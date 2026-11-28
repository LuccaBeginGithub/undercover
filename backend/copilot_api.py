"""Serve conversations and tool reads under the handler's identity."""

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from backend import copilot_reads, copilot_store, store
from backend.auth import SignedIn
from undercover_core.copilot import COPILOT_READS, Confirm, NewTurn, ReadTool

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
def turn(conversation_id: str, payload: NewTurn, handler: SignedIn) -> dict:
    """Admit one new message for this handler's conversation."""
    with store.database(write=True, serialized=False) as db:
        record = copilot_store.admit(
            db, conversation_id, handler.handler_id, payload.message
        )
    return {"conversation_id": conversation_id, "turn_id": record["id"]}


@router.post(
    "/conversations/{conversation_id}/turns/{turn_id}/confirm",
    operation_id="answer_copilot_confirmation",
    status_code=202,
)
def confirm(
    conversation_id: str, turn_id: str, payload: Confirm, handler: SignedIn
) -> dict:
    """Accept the signed-in handler's answer to a saved confirmation."""
    with store.database(write=True, serialized=False) as db:
        copilot_store.owned(db, conversation_id, handler.handler_id, lock=True)
        copilot_store.accept_answer(
            db, conversation_id, turn_id, payload.confirmation_id, payload.approved
        )
    return {"conversation_id": conversation_id, "turn_id": turn_id}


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

"""Own conversation admission, history and worker receipts."""

import json
from datetime import datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import Connection, select

from backend import schema, store
from undercover_core.model_choice import select_model

TURN_TIMEOUT = timedelta(minutes=20)
conversations, turns, steps = (
    schema.copilot_conversations,
    schema.copilot_turns,
    schema.copilot_steps,
)


def create(db: Connection, handler_id: str) -> dict:
    now = store.utc_now()
    record = {
        "id": str(uuid4()),
        "handler_id": handler_id,
        "title": None,
        "created_at": now,
        "updated_at": now,
    }
    db.execute(conversations.insert().values(**record))
    return record


def owned(
    db: Connection, identifier: str, handler_id: str, *, lock: bool = False
) -> dict:
    query = select(conversations).where(
        conversations.c.id == identifier, conversations.c.handler_id == handler_id
    )
    row = db.execute(query.with_for_update() if lock else query).mappings().first()
    if row is None:
        raise HTTPException(404, "Conversation not found.")
    return dict(row)


def list_for(db: Connection, handler_id: str) -> list[dict]:
    return [
        dict(row)
        for row in db.execute(
            select(conversations)
            .where(conversations.c.handler_id == handler_id)
            .order_by(conversations.c.updated_at.desc(), conversations.c.id)
        ).mappings()
    ]


def expired(record: dict) -> bool:
    return record["status"] == "working" and (
        datetime.fromisoformat(store.utc_now())
        - datetime.fromisoformat(record["working_since"])
        >= TURN_TIMEOUT
    )


def expire(db: Connection, identifier: str) -> None:
    cutoff = (datetime.fromisoformat(store.utc_now()) - TURN_TIMEOUT).isoformat()
    expired_ids = list(
        db.scalars(
            select(turns.c.id).where(
                turns.c.conversation_id == identifier,
                turns.c.status == "working",
                turns.c.working_since <= cutoff,
            )
        )
    )
    if expired_ids:
        db.execute(
            turns.update()
            .where(turns.c.id.in_(expired_ids))
            .values(
                status="stopped",
                error="Copilot stopped answering. You can send a new message.",
                finished_at=store.utc_now(),
            )
        )
        db.execute(
            steps.update()
            .where(steps.c.turn_id.in_(expired_ids), steps.c.status == "working")
            .values(
                status="failed", reason="The turn stopped.", finished_at=store.utc_now()
            )
        )


def ordered(db: Connection, identifier: str) -> list[dict]:
    return [
        dict(row)
        for row in db.execute(
            select(turns)
            .where(turns.c.conversation_id == identifier)
            .order_by(turns.c.created_at, turns.c.id)
        ).mappings()
    ]


def admit(db: Connection, identifier: str, handler_id: str, message: str) -> dict:
    conversation = owned(db, identifier, handler_id, lock=True)
    expire(db, identifier)
    if db.scalar(
        select(turns.c.id)
        .where(
            turns.c.conversation_id == identifier,
            turns.c.status.in_(("working", "waiting")),
        )
        .limit(1)
    ):
        raise HTTPException(
            409, "Finish the current turn or answer its confirmation first."
        )
    now = store.utc_now()
    record = {
        "id": str(uuid4()),
        "conversation_id": identifier,
        "message": message,
        "status": "working",
        "generation": str(uuid4()),
        "created_at": now,
        "working_since": now,
        "model": select_model(),
    }
    db.execute(turns.insert().values(**record))
    db.execute(
        conversations.update()
        .where(conversations.c.id == identifier)
        .values(
            title=conversation["title"] or " ".join(message.split())[:100],
            updated_at=now,
        )
    )
    return record


def get_turn(db: Connection, identifier: str, turn_id: str) -> dict:
    row = (
        db.execute(
            select(turns).where(
                turns.c.id == turn_id, turns.c.conversation_id == identifier
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(404, "Conversation turn not found.")
    return dict(row)


def accept_answer(
    db: Connection, identifier: str, turn_id: str, confirm: str, approved: bool
) -> dict:
    record = get_turn(db, identifier, turn_id)
    card = read_json(record["confirmation"])
    if record["status"] != "waiting" or not card or card["id"] != confirm:
        raise HTTPException(409, "This confirmation is no longer waiting.")
    return save(
        db,
        record,
        status="working",
        working_since=store.utc_now(),
        generation=str(uuid4()),
        accepted_at=None,
        consent="approved" if approved else "cancelled",
    )


def guard(
    db: Connection,
    identifier: str,
    turn_id: str,
    handler_id: str,
    generation: str,
) -> dict:
    owned(db, identifier, handler_id, lock=True)
    record = get_turn(db, identifier, turn_id)
    if (
        record["status"] != "working"
        or record["generation"] != generation
        or expired(record)
    ):
        raise HTTPException(409, "This turn no longer owns the work.")
    return record


def save(db: Connection, record: dict, **values) -> dict:
    db.execute(turns.update().where(turns.c.id == record["id"]).values(**values))
    return record | values


def write_step(db: Connection, turn_id: str, values: dict) -> None:
    table = steps
    step_id = values.pop("step_id")
    current = db.scalar(
        select(table.c.status).where(table.c.turn_id == turn_id, table.c.id == step_id)
    )
    now = store.utc_now()
    if current is None and values["status"] == "working":
        db.execute(
            table.insert().values(turn_id=turn_id, id=step_id, started_at=now, **values)
        )
    elif current == "working" and values["status"] != "working":
        db.execute(
            table.update()
            .where(table.c.turn_id == turn_id, table.c.id == step_id)
            .values(**values, finished_at=now)
        )


def read_json(value: str | None):
    return json.loads(value) if value else None


def view_turn(record: dict, cards: list[dict]) -> dict:
    public = {
        key: value
        for key, value in record.items()
        if key not in {"generation", "consent", "accepted_at"}
    }
    public["confirmation"] = None
    if record["status"] == "waiting":
        public["confirmation"] = {
            key: value
            for key, value in (read_json(record["confirmation"]) or {}).items()
            if key != "revision"
        }
    return public | {
        "steps": cards,
        "report": read_json(record["report"]),
        "cost": float(record["cost"]),
    }


def view(db: Connection, identifier: str, handler_id: str) -> dict:
    conversation = owned(db, identifier, handler_id, lock=True)
    expire(db, identifier)
    grouped: dict[str, list[dict]] = {}
    for row in db.execute(
        select(steps)
        .join(turns)
        .where(turns.c.conversation_id == identifier)
        .order_by(steps.c.started_at, steps.c.id)
    ).mappings():
        grouped.setdefault(row["turn_id"], []).append(dict(row))
    return conversation | {
        "turns": [
            view_turn(record, grouped.get(record["id"], []))
            for record in ordered(db, identifier)
        ]
    }


def finish(
    db: Connection,
    record: dict,
    *,
    answer: str | None,
    error: str | None,
    report: dict | None,
) -> None:
    now = store.utc_now()
    save(
        db,
        record,
        status="failed" if error else "done",
        answer=answer,
        error=error,
        report=json.dumps(report) if report else None,
        finished_at=now,
        confirmation=None,
    )
    db.execute(
        steps.update()
        .where(steps.c.turn_id == record["id"], steps.c.status == "working")
        .values(
            status="failed",
            reason="The turn ended before this step finished.",
            finished_at=now,
        )
    )
    db.execute(
        conversations.update()
        .where(conversations.c.id == record["conversation_id"])
        .values(updated_at=now)
    )

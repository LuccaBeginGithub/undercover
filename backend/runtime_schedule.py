"""Serialize durable execution admission and manage worker ownership."""

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Connection, select, text

from backend import claim_work, round_store, schema, store, work_guard, worker_client
from undercover_core.service_auth import require_agent

router = APIRouter(
    prefix="/api/agent/executions", dependencies=[Depends(require_agent)]
)
EXPIRED_REASON = "The agent stopped answering"
TITLES = {
    "dispatch": "A dispatch",
    "evaluation": "An evaluation",
    "round": "An improvement round",
}


def execution(db: Connection, *, lock: bool = False) -> dict | None:
    table = schema.runtime_executions
    query = (
        select(table)
        .where(table.c.released_at.is_(None))
        .order_by(table.c.started_at)
        .limit(1)
    )
    row = db.execute(query.with_for_update() if lock else query).mappings().first()
    return dict(row) if row else None


def require_owner(db: Connection, task_id: str | None, target_id: str) -> dict:
    task = execution(db, lock=True)
    if not task or task["id"] != task_id or task["target_id"] != target_id:
        raise HTTPException(409, "This execution no longer owns the work.")
    if not task["accepted_at"] or not fresh(task):
        raise HTTPException(409, "This execution no longer owns the work.")
    return task


def guard_managed(
    db: Connection, task_id: str | None, target_id: str, *, lock: bool = True
) -> None:
    table = schema.runtime_executions
    if task_id:
        work_guard.execution(db, task_id, store.utc_now(), lock=lock)
        if (
            db.scalar(select(table.c.target_id).where(table.c.id == task_id))
            == target_id
        ):
            return
        raise HTTPException(409, "This execution does not own the assignment.")
    if db.scalar(select(table.c.id).where(table.c.target_id == target_id).limit(1)):
        raise HTTPException(409, "An execution receipt is required.")


def fresh(record: dict) -> bool:
    return claim_work.live(
        max(record["heartbeat_at"] or record["started_at"], record["started_at"]),
        store.utc_now(),
    )


def run_expired(db: Connection, run: dict) -> bool:
    task = execution(db)
    if task and task["target_id"] == owner(db, run["id"]):
        return not fresh(task)
    return not claim_work.live(run["started_at"], store.utc_now())


def reached_gate(db: Connection) -> None:
    task = execution(db, lock=True)
    if task and fresh(task):
        raise HTTPException(409, f"{TITLES[task['kind']]} is already running.")
    if task:
        stop_task(db, task, EXPIRED_REASON)
    reconcile_previous_build(db)


def reconcile_previous_build(db: Connection) -> None:
    # Older deployments have running records without an execution receipt.
    running = db.execute(
        select(schema.runs).where(schema.runs.c.status == "running")
    ).mappings()
    for run in running:
        if claim_work.live(run["started_at"], store.utc_now()):
            kind = "dispatch" if run["dataset"] == "queue" else "evaluation"
            raise HTTPException(409, f"{TITLES[kind]} is already running.")
        stop_run(db, run["id"], EXPIRED_REASON)
    round_record = round_store.active(db)
    if not round_record or round_record["status"] in round_store.WAITING:
        return
    if claim_work.live(round_record["started_at"], store.utc_now()):
        raise HTTPException(409, "An improvement round is already running.")
    stop_round(db, round_record, EXPIRED_REASON)


def reserve(
    db: Connection, target_id: str, kind: str, operation: str, handler_id: str
) -> str:
    identifier = str(uuid4())
    db.execute(
        schema.runtime_executions.insert().values(
            id=identifier,
            target_id=target_id,
            kind=kind,
            operation=operation,
            handler_id=handler_id,
            started_at=store.utc_now(),
        )
    )
    return identifier


def accept(db: Connection, target_id: str, operation: str) -> dict:
    task = execution(db, lock=True)
    if (
        not task
        or task["target_id"] != target_id
        or task["operation"] != operation
        or task["accepted_at"]
        or not fresh(task)
    ):
        raise HTTPException(
            409, "This work assignment is unavailable or already accepted."
        )
    accepted = store.utc_now()
    update(db, task["id"], accepted_at=accepted, heartbeat_at=accepted)
    return task | {"accepted_at": accepted, "heartbeat_at": accepted}


def update(db: Connection, task_id: str, **fields: str) -> None:
    table = schema.runtime_executions
    db.execute(table.update().where(table.c.id == task_id).values(**fields))


def release(db: Connection, task_id: str) -> None:
    update(db, task_id, released_at=store.utc_now())


def owner(db: Connection, run_id: str) -> str:
    table = schema.run_versions
    return db.scalar(select(table.c.round_id).where(table.c.run_id == run_id)) or run_id


def update_run(
    db: Connection, run_id: str, status: str, reason: str | None = None
) -> bool:
    tables = schema.runs
    result = db.execute(
        tables.update()
        .where(tables.c.id == run_id, tables.c.status == "running")
        .values(status=status, finished_at=store.utc_now(), stop_reason=reason)
    )
    if not result.rowcount:
        return False
    db.execute(
        text("""
        UPDATE swarm_run_claims
        SET final_status=(SELECT status FROM claims WHERE id=swarm_run_claims.claim_id),
            final_outcome=(SELECT outcome FROM decisions
                           WHERE claim_id=swarm_run_claims.claim_id),
            final_cents=(SELECT cents FROM decisions
                         WHERE claim_id=swarm_run_claims.claim_id)
        WHERE run_id=:run_id AND final_status IS NULL
    """),
        {"run_id": run_id},
    )
    return True


def stop_run(db: Connection, run_id: str, reason: str) -> None:
    update_run(db, run_id, "stopped", reason)


def stop_round(db: Connection, record: dict, reason: str) -> dict:
    bindings, runs = schema.run_versions, schema.runs
    children = list(
        db.scalars(
            select(bindings.c.run_id)
            .join(runs, runs.c.id == bindings.c.run_id)
            .where(bindings.c.round_id == record["id"], runs.c.status == "running")
        )
    )
    for run_id in children:
        stop_run(db, run_id, reason)
    if record["status"] not in round_store.TERMINAL:
        record = round_store.save(
            db, record | {"status": "stopped", "stop_reason": reason}
        )
    return record


def stop_task(db: Connection, task: dict, reason: str) -> None:
    if task["kind"] == "round":
        stop_round(db, round_store.read(db, task["target_id"]), reason)
    else:
        stop_run(db, task["target_id"], reason)
    release(db, task["id"])


def deliver(payload: dict, identifier: str, task_id: str) -> dict:
    try:
        worker_client.send(payload, identifier)
    except worker_client.DeliveryError as exc:
        if exc.definite:
            compensate(task_id, exc.reason)
        raise exc.http_error() from exc
    return {"id": identifier}


def compensate(task_id: str, reason: str) -> None:
    with store.database(write=True) as db:
        task = execution(db, lock=True)
        if not task or task["id"] != task_id or task["accepted_at"]:
            return
        if task["operation"] in {"carry_round_on", "recover_round"}:
            record = round_store.read(db, task["target_id"])
            pending = record.pop("pending_work")
            round_store.save(db, pending["previous"])
            release(db, task_id)
        else:
            stop_task(db, task, reason)


@router.post("/{task_id}/heartbeat", operation_id="heartbeat_runtime_execution")
def heartbeat(task_id: str) -> dict:
    """Renew the execution slot held by a running agent."""
    with store.database(write=True) as db:
        task = execution(db, lock=True)
        if (
            not task
            or task["id"] != task_id
            or not task["accepted_at"]
            or not fresh(task)
        ):
            raise HTTPException(409, "This execution no longer owns the work.")
        update(db, task_id, heartbeat_at=store.utc_now())
    return {"owned": True}

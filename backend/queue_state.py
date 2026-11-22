"""Store the eligible claims and the queue agent's ordered plan."""

import json
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import Connection, text


def start(db: Connection, cap: int | None) -> tuple[str, int]:
    eligible = db.execute(
        text("SELECT id FROM claims WHERE status='waiting'")
    ).fetchall()
    if not eligible:
        raise HTTPException(409, "There are no waiting claims.")
    target = min(len(eligible), cap) if cap is not None else len(eligible)
    db.execute(text("DELETE FROM queue_review WHERE id=1"))
    db.execute(
        text("INSERT INTO queue_review VALUES (1, 'running', :p0, 0, 0)"),
        {"p0": target},
    )
    run_id = str(uuid4())
    db.execute(
        text("INSERT INTO queue_runs(id, run_id) VALUES (1, :p0)"), {"p0": run_id}
    )
    db.execute(
        text("INSERT INTO queue_items(run_id, claim_id) VALUES (:p0, :p1)"),
        [{"p0": run_id, "p1": row[0]} for row in eligible],
    )
    return run_id, target


def progress(db: Connection) -> dict | None:
    row = db.execute(
        text("""SELECT status, total, attempted, needs_retry, run_id, summary
        FROM queue_review LEFT JOIN queue_runs USING(id) WHERE id=1""")
    ).fetchone()
    if row is None:
        return None
    result = dict(row._mapping)
    result["items"] = [
        dict(item._mapping)
        for item in db.execute(
            text("""SELECT i.claim_id, i.state, i.attempts, d.outcome,
            CAST(d.cents / 100.0 AS FLOAT) AS payout, c.status AS claim_status
            FROM queue_items i
            JOIN claims c ON c.id=i.claim_id LEFT JOIN decisions d ON d.claim_id=c.id
            WHERE i.run_id=:p0 AND i.position IS NOT NULL ORDER BY i.position"""),
            {"p0": row.run_id},
        )
    ]
    return result


def active(db: Connection, run_id: str) -> int:
    row = db.execute(
        text("""SELECT total FROM queue_review JOIN queue_runs USING(id)
        WHERE run_id=:p0 AND status='running'"""),
        {"p0": run_id},
    ).fetchone()
    if row is None:
        raise HTTPException(409, "This queue run is no longer active.")
    return int(row.total)


def eligible(db: Connection, run_id: str) -> dict:
    target = active(db, run_id)
    claims = db.execute(
        text("""SELECT i.claim_id, c.evidence
        FROM queue_items i JOIN claims c ON c.id=i.claim_id
        WHERE i.run_id=:p0 AND c.status='waiting' ORDER BY i.claim_id"""),
        {"p0": run_id},
    )
    return {
        "target": target,
        "waiting": [
            {
                "claim_id": row.claim_id,
                "claim_type": json.loads(row.evidence)["claim_type"],
            }
            for row in claims
        ],
    }


def set_plan(db: Connection, run_id: str, claim_ids: list[str]) -> None:
    target = active(db, run_id)
    existing = {
        row.claim_id: row.attempts
        for row in db.execute(
            text("SELECT claim_id, attempts FROM queue_items WHERE run_id=:p0"),
            {"p0": run_id},
        )
    }
    chosen = set(claim_ids)
    started = {claim_id for claim_id, attempts in existing.items() if attempts}
    if len(claim_ids) != len(chosen) or len(chosen) > target:
        raise HTTPException(409, "List each claim once and stay within the run target.")
    if not chosen <= existing.keys() or not started <= chosen:
        raise HTTPException(409, "Use eligible claims and keep every started item.")
    db.execute(
        text("UPDATE queue_items SET position=NULL WHERE run_id=:p0"), {"p0": run_id}
    )
    if not claim_ids:
        return
    db.execute(
        text("UPDATE queue_items SET position=:p0 WHERE run_id=:p1 AND claim_id=:p2"),
        [
            {"p0": position, "p1": run_id, "p2": claim_id}
            for position, claim_id in enumerate(claim_ids)
        ],
    )


def admit(db: Connection, run_id: str, claim_id: str) -> None:
    active(db, run_id)
    if db.execute(
        text("SELECT 1 FROM queue_items WHERE run_id=:p0 AND state='in_progress'"),
        {"p0": run_id},
    ).fetchone():
        raise HTTPException(409, "A claim is already in progress. Try again after it.")
    change = db.execute(
        text("""UPDATE queue_items SET attempts=attempts+1, state='in_progress'
        WHERE run_id=:p0 AND claim_id=:p1 AND position IS NOT NULL AND state='todo'
        AND EXISTS (SELECT 1 FROM claims WHERE id=:p2 AND status='waiting')"""),
        {"p0": run_id, "p1": claim_id, "p2": claim_id},
    )
    if not change.rowcount:
        raise HTTPException(409, "That claim is not waiting on the active to-do list.")


def close_item(db: Connection, claim_id: str, status: str) -> None:
    state = {"waiting": "todo", "needs_handler": "needs_handler"}.get(status, "done")
    db.execute(
        text(
            "UPDATE queue_items SET state=:p0 WHERE claim_id=:p1 "
            "AND state='in_progress'"
        ),
        {"p0": state, "p1": claim_id},
    )
    db.execute(
        text("""UPDATE queue_review SET attempted=(
            SELECT count(*) FROM queue_items WHERE attempts>0
        ), needs_retry=(
            SELECT count(*) FROM queue_items WHERE attempts>0 AND state='todo'
        ) WHERE id=1 AND EXISTS (SELECT 1 FROM queue_runs)""")
    )


def remaining(db: Connection, run_id: str) -> dict:
    target = active(db, run_id)
    items = db.execute(
        text("""SELECT claim_id, attempts, state FROM queue_items WHERE run_id=:p0
        ORDER BY position IS NULL, position, claim_id"""),
        {"p0": run_id},
    ).fetchall()
    started = [item for item in items if item.attempts]
    slots = target - len(started)
    unfinished = [
        item.claim_id for item in started if item.state in ("todo", "in_progress")
    ]
    return {
        "complete": not slots and not unfinished,
        "remaining_slots": slots,
        "unfinished": unfinished,
        "available": [item.claim_id for item in items if not item.attempts]
        if slots
        else [],
    }


def finish_run(db: Connection, run_id: str, *, interrupted: bool) -> None:
    check = remaining(db, run_id)
    finished = not interrupted and check["complete"]
    status = "finished" if finished else "interrupted"
    counts = db.execute(
        text("""SELECT count(d.claim_id) AS decided, count(*) FILTER (
            WHERE c.status='waiting_for_sign_off') AS sign_off, count(*) FILTER (
            WHERE i.state='needs_handler') AS handler,
            count(*) FILTER (WHERE d.outcome='approve') AS approved,
            count(*) FILTER (WHERE d.outcome='decline') AS declined,
            count(*) FILTER (WHERE d.outcome='refer') AS referred
        FROM queue_items i JOIN claims c ON c.id=i.claim_id
        LEFT JOIN decisions d ON d.claim_id=i.claim_id
        WHERE i.run_id=:p0 AND i.attempts>0"""),
        {"p0": run_id},
    ).one()
    summary = (
        f"Queue review {status}. {counts.decided} decided "
        f"({counts.approved} approved, {counts.declined} declined, "
        f"{counts.referred} referred), {counts.sign_off} awaiting sign-off, "
        f"{counts.handler} left for a handler."
    )
    if not finished:
        pending = check["remaining_slots"] + len(check["unfinished"])
        summary += f" {pending} still to review within this run's target."
    complete(db, run_id, status, summary)


def complete(db: Connection, run_id: str, status: str, summary: str) -> None:
    db.execute(
        text("UPDATE queue_runs SET summary=:p0 WHERE run_id=:p1"),
        {"p0": summary, "p1": run_id},
    )
    db.execute(
        text("""UPDATE queue_review SET status=:p0 WHERE status='running'
        AND id=(SELECT id FROM queue_runs WHERE run_id=:p1)"""),
        {"p0": status, "p1": run_id},
    )


def resume(db: Connection) -> dict | None:
    run = progress(db)
    if run is None or run["run_id"] is None or run["status"] == "finished":
        return None
    if run["status"] == "interrupted":
        db.execute(text("UPDATE queue_review SET status='running' WHERE id=1"))
        run["status"] = "running"
    return run

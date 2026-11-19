"""Store the eligible claims and the queue agent's ordered plan."""

import sqlite3
from uuid import uuid4

from fastapi import HTTPException


def initialize(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS queue_runs(
        id INTEGER PRIMARY KEY REFERENCES queue_review ON DELETE CASCADE CHECK (id=1),
        run_id TEXT NOT NULL UNIQUE, summary TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS queue_items(
        run_id TEXT NOT NULL REFERENCES queue_runs(run_id) ON DELETE CASCADE,
        claim_id TEXT NOT NULL REFERENCES claims, position INTEGER,
        attempts INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'todo',
        PRIMARY KEY(run_id, claim_id))""")


def start(db: sqlite3.Connection, cap: int | None) -> tuple[str, int]:
    eligible = db.execute("SELECT id FROM claims WHERE status='waiting'").fetchall()
    if not eligible:
        raise HTTPException(409, "There are no waiting claims.")
    target = min(len(eligible), cap) if cap is not None else len(eligible)
    db.execute("DELETE FROM queue_review WHERE id=1")
    db.execute("INSERT INTO queue_review VALUES (1, 'running', ?, 0, 0)", (target,))
    run_id = str(uuid4())
    db.execute("INSERT INTO queue_runs(id, run_id) VALUES (1, ?)", (run_id,))
    db.executemany(
        "INSERT INTO queue_items(run_id, claim_id) VALUES (?, ?)",
        [(run_id, row["id"]) for row in eligible],
    )
    return run_id, target


def progress(db: sqlite3.Connection) -> dict | None:
    row = db.execute("""SELECT status, total, attempted, needs_retry, run_id, summary
        FROM queue_review LEFT JOIN queue_runs USING(id) WHERE id=1""").fetchone()
    if row is None:
        return None
    result = dict(row)
    result["items"] = [
        dict(item)
        for item in db.execute(
            """SELECT i.claim_id, i.state, i.attempts, d.outcome,
            d.cents / 100.0 AS payout, c.status AS claim_status FROM queue_items i
            JOIN claims c ON c.id=i.claim_id LEFT JOIN decisions d ON d.claim_id=c.id
            WHERE i.run_id=? AND i.position IS NOT NULL ORDER BY i.position""",
            (row["run_id"],),
        )
    ]
    return result


def active(db: sqlite3.Connection, run_id: str) -> int:
    row = db.execute(
        """SELECT total FROM queue_review JOIN queue_runs USING(id)
        WHERE run_id=? AND status='running'""",
        (run_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(409, "This queue run is no longer active.")
    return int(row["total"])


def eligible(db: sqlite3.Connection, run_id: str) -> dict:
    target = active(db, run_id)
    claims = db.execute(
        """SELECT i.claim_id, json_extract(c.evidence, '$.claim_type') AS claim_type
        FROM queue_items i JOIN claims c ON c.id=i.claim_id
        WHERE i.run_id=? AND c.status='waiting' ORDER BY i.claim_id""",
        (run_id,),
    )
    return {"target": target, "waiting": [dict(row) for row in claims]}


def set_plan(db: sqlite3.Connection, run_id: str, claim_ids: list[str]) -> None:
    target = active(db, run_id)
    existing = {
        row["claim_id"]: row["attempts"]
        for row in db.execute(
            "SELECT claim_id, attempts FROM queue_items WHERE run_id=?", (run_id,)
        )
    }
    chosen = set(claim_ids)
    started = {claim_id for claim_id, attempts in existing.items() if attempts}
    if len(claim_ids) != len(chosen) or len(chosen) > target:
        raise HTTPException(409, "List each claim once and stay within the run target.")
    if not chosen <= existing.keys() or not started <= chosen:
        raise HTTPException(409, "Use eligible claims and keep every started item.")
    db.execute("UPDATE queue_items SET position=NULL WHERE run_id=?", (run_id,))
    db.executemany(
        "UPDATE queue_items SET position=? WHERE run_id=? AND claim_id=?",
        [(position, run_id, claim_id) for position, claim_id in enumerate(claim_ids)],
    )


def admit(db: sqlite3.Connection, run_id: str, claim_id: str) -> None:
    active(db, run_id)
    if db.execute(
        "SELECT 1 FROM queue_items WHERE run_id=? AND state='in_progress'",
        (run_id,),
    ).fetchone():
        raise HTTPException(409, "A claim is already in progress. Try again after it.")
    change = db.execute(
        """UPDATE queue_items SET attempts=attempts+1, state='in_progress'
        WHERE run_id=? AND claim_id=? AND position IS NOT NULL AND state='todo'
        AND EXISTS (SELECT 1 FROM claims WHERE id=? AND status='waiting')""",
        (run_id, claim_id, claim_id),
    )
    if not change.rowcount:
        raise HTTPException(409, "That claim is not waiting on the active to-do list.")


def close_item(db: sqlite3.Connection, claim_id: str, status: str) -> None:
    state = {"waiting": "todo", "needs_handler": "needs_handler"}.get(status, "done")
    db.execute(
        "UPDATE queue_items SET state=? WHERE claim_id=? AND state='in_progress'",
        (state, claim_id),
    )
    db.execute(
        """UPDATE queue_review SET attempted=(
            SELECT count(*) FROM queue_items WHERE attempts>0
        ), needs_retry=(
            SELECT count(*) FROM queue_items WHERE attempts>0 AND state='todo'
        ) WHERE id=1 AND EXISTS (SELECT 1 FROM queue_runs)"""
    )


def remaining(db: sqlite3.Connection, run_id: str) -> dict:
    target = active(db, run_id)
    items = db.execute(
        """SELECT claim_id, attempts, state FROM queue_items WHERE run_id=?
        ORDER BY position IS NULL, position, claim_id""",
        (run_id,),
    ).fetchall()
    started = [item for item in items if item["attempts"]]
    slots = target - len(started)
    unfinished = [
        item["claim_id"] for item in started if item["state"] in ("todo", "in_progress")
    ]
    return {
        "complete": not slots and not unfinished,
        "remaining_slots": slots,
        "unfinished": unfinished,
        "available": [item["claim_id"] for item in items if not item["attempts"]]
        if slots
        else [],
    }


def finish_run(db: sqlite3.Connection, run_id: str, *, interrupted: bool) -> None:
    check = remaining(db, run_id)
    finished = not interrupted and check["complete"]
    status = "finished" if finished else "interrupted"
    counts = db.execute(
        """SELECT count(d.claim_id) AS decided, count(*) FILTER (
            WHERE c.status='waiting_for_sign_off') AS sign_off, count(*) FILTER (
            WHERE i.state='needs_handler') AS handler,
            count(*) FILTER (WHERE d.outcome='approve') AS approved,
            count(*) FILTER (WHERE d.outcome='decline') AS declined,
            count(*) FILTER (WHERE d.outcome='refer') AS referred
        FROM queue_items i JOIN claims c ON c.id=i.claim_id
        LEFT JOIN decisions d ON d.claim_id=i.claim_id
        WHERE i.run_id=? AND i.attempts>0""",
        (run_id,),
    ).fetchone()
    summary = (
        f"Queue review {status}. {counts['decided']} decided "
        f"({counts['approved']} approved, {counts['declined']} declined, "
        f"{counts['referred']} referred), {counts['sign_off']} awaiting sign-off, "
        f"{counts['handler']} left for a handler."
    )
    if not finished:
        pending = check["remaining_slots"] + len(check["unfinished"])
        summary += f" {pending} still to review within this run's target."
    complete(db, run_id, status, summary)


def complete(db: sqlite3.Connection, run_id: str, status: str, summary: str) -> None:
    db.execute("UPDATE queue_runs SET summary=? WHERE run_id=?", (summary, run_id))
    db.execute(
        """UPDATE queue_review SET status=? WHERE status='running'
        AND id=(SELECT id FROM queue_runs WHERE run_id=?)""",
        (status, run_id),
    )

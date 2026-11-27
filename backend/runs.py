"""Run membership, lifecycle and dashboard summaries."""

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import Connection, case, func, select, text

from backend import (
    agent_service,
    claim_work,
    configuration,
    evaluations,
    judge,
    metrics,
    round_store,
    schema,
    store,
)
from backend.auth import SignedIn
from undercover_core.contracts import Concurrency, RunStart
from undercover_core.service_auth import require_agent

router = APIRouter(prefix="/api")
agent_router = APIRouter(
    prefix="/api/agent/runs", dependencies=[Depends(require_agent)]
)


class DispatchStart(BaseModel):
    concurrency: Concurrency


class EvaluationStart(DispatchStart):
    dataset: Literal["evaluation", "held_out"]
    tiny: bool


class RegisterRun(RunStart):
    run_id: str
    model: str
    reasoning_effort: str
    skip_claims: list[str]
    version: int | None
    round_id: str | None


class FinishRun(BaseModel):
    stopped: bool


def queue_candidates(db: Connection, excluded: set[str]) -> list[str]:
    rows = db.execute(
        text("""
        SELECT c.id, c.evidence FROM claims c
        LEFT JOIN evaluation_copies e ON e.claim_id=c.id
        WHERE c.status IN ('waiting', 'in_progress', 'sent_back') AND e.claim_id IS NULL
    """)
    )
    ordered = sorted(
        (json.loads(row.evidence).get("submitted_on", ""), row.id)
        for row in rows
        if row.id not in excluded and not claim_work.active(db, row.id)
    )
    return [claim_id for _, claim_id in ordered]


def active(db: Connection) -> bool:
    runs = schema.runs
    return (
        db.scalar(select(runs.c.id).where(runs.c.status == "running").limit(1))
        is not None
    )


def create(db: Connection, spec: RegisterRun) -> list[str]:
    if active(db):
        raise HTTPException(409, "A dispatch or evaluation is already running.")
    db.execute(
        schema.runs.insert().values(
            id=spec.run_id,
            dataset=spec.dataset,
            tiny=int(spec.tiny),
            concurrency=spec.concurrency,
            model=spec.model,
            reasoning_effort=spec.reasoning_effort,
            status="running",
            started_at=store.utc_now(),
        )
    )
    version = spec.version or configuration.current(db)["id"]
    db.execute(
        schema.run_versions.insert().values(
            run_id=spec.run_id, version=version, round_id=spec.round_id
        )
    )
    ids = (
        queue_candidates(db, set(spec.skip_claims))
        if spec.dataset == "queue"
        else evaluations.copies(db, spec.run_id, spec.dataset, spec.tiny)
    )
    if ids:
        db.execute(
            schema.run_claims.insert(),
            [
                dict(run_id=spec.run_id, claim_id=claim_id, position=index)
                for index, claim_id in enumerate(ids)
            ],
        )
    return ids


def claim_rows(
    db: Connection, run_ids: list[str], *, with_explanations: bool = True
) -> dict[str, list[dict]]:
    member, claim, decision = schema.run_claims, schema.claims, schema.decisions
    pending = member.c.final_status.is_(None)
    query = (
        select(
            member.c.run_id,
            member.c.claim_id,
            func.coalesce(member.c.final_status, claim.c.status).label("status"),
            case((pending, decision.c.outcome), else_=member.c.final_outcome).label(
                "outcome"
            ),
            case((pending, decision.c.cents), else_=member.c.final_cents).label(
                "cents"
            ),
        )
        .select_from(member)
        .join(claim, claim.c.id == member.c.claim_id)
        .outerjoin(decision, decision.c.claim_id == member.c.claim_id)
        .where(member.c.run_id.in_(run_ids))
        .order_by(member.c.run_id, member.c.position)
    )
    if with_explanations:
        query = query.add_columns(decision.c.reason, decision.c.section)
    by_run: dict[str, list[dict]] = {}
    for row in db.execute(query).mappings():
        item = dict(row)
        by_run.setdefault(item.pop("run_id"), []).append(item)
    return by_run


def items(db: Connection, run_id: str) -> list[dict]:
    totals = metrics.summarize(db, run_id)
    rows = claim_rows(db, [run_id]).get(run_id, [])
    return [
        dict(
            row,
            **totals.get(
                row["claim_id"],
                {
                    "cost": 0.0,
                    "seconds": 0.0,
                    "started_at": None,
                    "missing_usage": 0,
                },
            ),
        )
        for row in rows
    ]


def details(db: Connection, run: dict) -> dict:
    claims = items(db, run["id"])
    outcomes = {
        key: sum(row["outcome"] == key for row in claims)
        for key in ("approve", "decline", "refer")
    }
    binding = (
        db.execute(
            select(schema.run_versions).where(schema.run_versions.c.run_id == run["id"])
        )
        .mappings()
        .first()
    )
    return {
        **run,
        "version": binding["version"] if binding else None,
        "round_id": binding["round_id"] if binding else None,
        "tiny": bool(run["tiny"]),
        "items": claims,
        "outcomes": outcomes,
        "cost": sum(row["cost"] for row in claims),
        "claim_seconds": sum(row["seconds"] for row in claims),
        "seconds": metrics.seconds_between(
            run["started_at"], run["finished_at"] or store.utc_now()
        ),
        "missing_usage": sum(row["missing_usage"] for row in claims),
    }


def finish(db: Connection, run_id: str, status: str) -> bool:
    table = schema.runs
    changed = db.execute(
        table.update()
        .where(table.c.id == run_id, table.c.status == "running")
        .values(status=status, finished_at=store.utc_now())
    )
    if not changed.rowcount:
        return False
    members = schema.run_claims
    rows = items(db, run_id)
    for row in rows:
        db.execute(
            members.update()
            .where(members.c.run_id == run_id, members.c.claim_id == row["claim_id"])
            .values(
                final_status=row["status"],
                final_outcome=row["outcome"],
                final_cents=row["cents"],
            )
        )

    return True


@router.post("/dispatches", operation_id="start_dispatch", status_code=202)
def start_dispatch(spec: DispatchStart, _handler: SignedIn) -> dict:
    """Ask the agent service to start a claims dispatch."""
    return agent_service.start(
        dict(concurrency=spec.concurrency, dataset="queue", tiny=False)
    )


@router.get("/dispatches/latest", operation_id="read_latest_dispatch")
def latest_dispatch(_handler: SignedIn) -> dict | None:
    """Read the latest dispatch and its claim statuses."""
    table = schema.runs
    with store.database() as db:
        run = (
            db.execute(
                select(table)
                .where(table.c.dataset == "queue")
                .order_by(table.c.started_at.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
        return details(db, dict(run)) if run is not None else None


@router.post("/evaluations", operation_id="start_evaluation", status_code=202)
def start_evaluation(spec: EvaluationStart, _handler: SignedIn) -> dict:
    """Ask the agent service to evaluate one labelled dataset."""
    return agent_service.start(spec.model_dump())


@router.get("/evaluations", operation_id="list_evaluations")
def list_evaluations(_handler: SignedIn) -> list[dict]:
    """List evaluations and their scores, newest first."""
    table = schema.runs
    with store.database() as db:
        rows = (
            db.execute(
                select(table)
                .where(table.c.dataset != "queue")
                .order_by(table.c.started_at.desc())
            )
            .mappings()
            .all()
        )
        return [evaluation_result(db, dict(row), include_items=False) for row in rows]


def evaluation_result(db: Connection, run: dict, *, include_items: bool) -> dict:
    result = evaluations.score(db, details(db, run))
    if not include_items:
        result.pop("items")
    return result


@router.get("/evaluations/{run_id}", operation_id="read_evaluation")
def read_evaluation(run_id: str, _handler: SignedIn) -> dict:
    """Compare the agent and handler decisions for an evaluation."""
    table = schema.runs
    with store.database() as db:
        row = (
            db.execute(
                select(table).where(table.c.id == run_id, table.c.dataset != "queue")
            )
            .mappings()
            .first()
        )
        if row is None:
            raise HTTPException(404, "Evaluation not found.")
        return evaluation_result(db, dict(row), include_items=True)


@agent_router.post("", operation_id="register_swarm_run")
def register_run(spec: RegisterRun) -> dict:
    """Create a run and save the claims assigned to it."""
    with store.database(write=True) as db:
        ids = create(db, spec)
    return {"id": spec.run_id, "claims": ids}


@agent_router.get("/{run_id}/assignment", operation_id="read_run_assignment")
def assignment(run_id: str) -> dict:
    """Read the saved configuration and claims assigned to a running task."""
    with store.database() as db:
        table = schema.runs
        row = db.execute(select(table).where(table.c.id == run_id)).mappings().first()
        if not row or row["status"] != "running":
            raise HTTPException(409, "This run is no longer running.")
        members = schema.run_claims
        claims = list(
            db.scalars(
                select(members.c.claim_id)
                .where(members.c.run_id == run_id)
                .order_by(members.c.position)
            )
        )
    return {
        "claims": claims,
        "dataset": row["dataset"],
        "tiny": bool(row["tiny"]),
        "concurrency": row["concurrency"],
    }


def grade_run(run_id: str) -> list[dict]:
    table = schema.runs
    with store.database() as db:
        row = (
            db.execute(
                select(table).where(
                    table.c.id == run_id,
                    table.c.status == "running",
                    table.c.dataset != "queue",
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            return []
        result = evaluation_result(db, dict(row), include_items=True)
    claims = result["items"]
    grades = judge.grade_batch(claims, result["model"])
    return [
        dict(claim_id=claim["claim_id"], value=json.dumps(grade))
        for claim, grade in zip(claims, grades, strict=True)
    ]


@agent_router.post("/{run_id}/finish", operation_id="finish_swarm_run")
def finish_run(run_id: str, outcome: FinishRun) -> dict:
    """Capture final claim state and grade completed evaluations."""
    with store.database() as db:
        cutoff = not round_store.can_start_claim(db, run_id)
    stopped = outcome.stopped or cutoff
    grades = [] if stopped else grade_run(run_id)
    with store.database(write=True) as db:
        if finish(db, run_id, "stopped" if stopped else "finished") and grades:
            db.execute(schema.grades.insert(), grades)
    return {"id": run_id, "stopped": stopped}


@agent_router.post("/stop-running", operation_id="stop_interrupted_runs")
def stop_running() -> dict:
    """Mark runs left active by the previous service as stopped."""
    with store.database(write=True) as db:
        table = schema.runs
        rows = db.execute(
            select(table.c.id, table.c.dataset).where(table.c.status == "running")
        ).all()
        for row in rows:
            finish(db, row.id, "stopped")
        pending = db.scalars(
            select(schema.evaluation_copies.c.run_id)
            .join(
                schema.reviews,
                schema.reviews.c.claim_id == schema.evaluation_copies.c.claim_id,
            )
            .distinct()
        ).all()
        evaluations = set(pending) | {row.id for row in rows if row.dataset != "queue"}
    return {"stopped": len(rows), "evaluations": sorted(evaluations)}

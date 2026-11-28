"""Authorize Copilot actions and save receipts with their business writes."""

import json
from dataclasses import dataclass
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import Connection, select

from backend import (
    claim_work,
    copilot_intent,
    copilot_reads,
    copilot_store,
    runs,
    schema,
    settlement,
    store,
)
from backend.auth import Handler
from undercover_core.contracts import RunStart
from undercover_core.copilot import ActionName, ActivityGrant

receipts = schema.copilot_actions


@dataclass(frozen=True)
class ActionResult:
    value: dict
    reservation: dict | None = None
    wake_claim: str | None = None


def intent(db: Connection, record: dict) -> copilot_intent.Intent:
    earlier = [
        turn
        for turn in copilot_store.ordered(db, record["conversation_id"])
        if turn["status"] == "done" and turn["id"] != record["id"]
    ]
    for turn in reversed(earlier):
        ids = copilot_intent.claims_in(turn["message"])
        if len(ids) == 1:
            return copilot_intent.requested(record["message"], next(iter(ids)))
    return copilot_intent.requested(record["message"], None)


def perform(
    db: Connection, record: dict, name: ActionName, handler: Handler
) -> ActionResult:
    grant = intent(db, record).grant
    if grant is None or name != grant.name:
        raise HTTPException(403, "This action was not requested by the handler.")
    prior = db.scalar(
        select(receipts.c.result).where(
            receipts.c.turn_id == record["id"], receipts.c.name == name
        )
    )
    if prior:
        return ActionResult(json.loads(prior))
    if name in {"start_dispatch", "start_evaluation"}:
        result = start(db, grant, handler)
    else:
        if not handler.can_approve_over_limit:
            raise HTTPException(403, "This action requires a senior claims handler.")
        result = review(db, record, grant, handler)
    if "confirmation" not in result.value:
        db.execute(
            receipts.insert().values(
                turn_id=record["id"], name=name, result=json.dumps(result.value)
            )
        )
    return result


def start(db: Connection, grant: ActivityGrant, handler: Handler) -> ActionResult:
    concurrency = grant.concurrency or copilot_reads.settings(db)["concurrency"]
    dataset = "queue" if grant.name == "start_dispatch" else grant.dataset
    spec = RunStart(
        concurrency=concurrency,
        dataset=dataset,
        tiny=grant.tiny if dataset != "queue" else False,
    )
    reservation = runs.reserve_start(db, spec, handler.handler_id)
    return ActionResult(
        {
            "id": reservation["id"],
            "dataset": dataset,
            "tiny": spec.tiny,
            "concurrency": spec.concurrency,
            "status": "running",
        },
        reservation=reservation,
    )


def requested_claim(db: Connection, grant: ActivityGrant) -> str:
    if grant.another:
        candidates = [
            (item["submitted_on"], item["claim_id"])
            for item in store.queue(db)
            if item["status"] == "waiting_for_sign_off"
            and item["claim_id"] != grant.claim_id
        ]
        if candidates:
            return min(candidates)[1]
        raise HTTPException(409, "There is no other payout waiting for sign-off.")
    if not grant.claim_id:
        raise HTTPException(422, "Give the claim ID.")
    return grant.claim_id


def review(
    db: Connection, record: dict, grant: ActivityGrant, handler: Handler
) -> ActionResult:
    if grant.name == "send_back_claim":
        claim_id = requested_claim(db, grant)
        store.lock_claim(db, claim_id)
        claim = settlement.archive_decision(db, claim_id, grant.note or "", handler)
        return ActionResult(
            {"claim_id": claim_id, "status": claim["status"], "note": grant.note},
            wake_claim=claim_id,
        )
    confirmation = copilot_store.read_json(record["confirmation"])
    if record["consent"] == "approved" and confirmation:
        return pay(db, confirmation, handler)
    if record["consent"]:
        raise HTTPException(409, "This payment has no approval.")
    if not confirmation:
        confirmation = prepare(db, requested_claim(db, grant))
        copilot_store.save(db, record, confirmation=json.dumps(confirmation))
    return ActionResult({"confirmation": public_card(confirmation)})


def details(db: Connection, claim_id: str) -> tuple[dict, str]:
    claim = copilot_reads.queue_claim(db, claim_id)
    decision = claim["decision"]
    if (
        claim["status"] != "waiting_for_sign_off"
        or not decision
        or decision["outcome"] != "approve"
    ):
        raise HTTPException(409, "This claim is not waiting for sign-off.")
    latest = claim_work.revision(db, claim_id)
    digest = sha256(
        json.dumps(
            [claim_id, decision, latest["id"] if latest else None], sort_keys=True
        ).encode()
    ).hexdigest()
    return claim, digest


def prepare(db: Connection, claim_id: str) -> dict:
    store.lock_claim(db, claim_id)
    claim, revision = details(db, claim_id)
    return {
        "id": str(uuid4()),
        "claim_id": claim_id,
        "customer": claim["customer"]["name"],
        "payout": claim["decision"]["payout"],
        "reason": claim["decision"]["reason"],
        "revision": revision,
    }


def public_card(card: dict) -> dict:
    return {key: value for key, value in card.items() if key != "revision"}


def pay(db: Connection, card: dict, handler: Handler) -> ActionResult:
    claim_id = card["claim_id"]
    store.lock_claim(db, claim_id)
    _, revision = details(db, claim_id)
    if card["revision"] != revision:
        raise HTTPException(409, "The held decision changed. Ask to sign off again.")
    paid = settlement.settle_signoff(db, claim_id, handler.handler_id)
    return ActionResult(
        {"claim_id": claim_id, "payment": paid["payment"]}, wake_claim=claim_id
    )

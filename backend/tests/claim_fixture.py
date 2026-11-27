"""Stage approved amounts in tests whose focus is outside the payout rules."""

from decimal import Decimal
from uuid import uuid4

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from backend import calculations, schema, store


def stage_payout(claim_id, amount):
    with store.database(write=True, claim_id=claim_id) as db:
        if store.detail(db, claim_id)["decision"]:
            return
        latest = calculations.latest(db, claim_id)
        if latest and latest[0] == Decimal(str(amount)) * 100:
            return
        reviews = schema.reviews
        if db.scalar(reviews.select().where(reviews.c.claim_id == claim_id)) is None:
            db.execute(
                reviews.insert().values(claim_id=claim_id, thread_id=str(uuid4()))
            )
        calculations.remember(
            db,
            claim_id,
            {
                "payout": amount,
                "calculation": [
                    {"step": "Eligible fixture expenses", "amount": amount}
                ],
                "needs_sign_off": False,
            },
        )


class CalculatingModel(GenericFakeChatModel):
    def _generate(self, messages, *args, **kwargs):
        result = super()._generate(messages, *args, **kwargs)
        claim_id = next(
            message.text.removeprefix("Review claim ").removesuffix(".")
            for message in messages
            if message.type == "human" and message.text.startswith("Review claim ")
        )
        reply = result.generations[0].message
        assert isinstance(reply, AIMessage)
        for call in reply.tool_calls:
            if call["name"] == "record_decision":
                draft = call["args"]["decision"]
                if draft["outcome"] == "approve" and draft["payout"] > 0:
                    stage_payout(claim_id, draft["payout"])
        return result

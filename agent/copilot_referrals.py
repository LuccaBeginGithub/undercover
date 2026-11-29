"""Answer direct questions about saved referral decisions."""

import re

from agent.copilot_client import TurnContext

QUESTIONS = (
    re.compile(r"why (?:was|were|is|are) (.+?) (?:referred|sent to a handler)", re.I),
    re.compile(
        r"(.*?)\s*(?:分别)?(?:为什么|为何)\s*被?\s*(?:refer(?:red)?|转人工)", re.I
    ),
    re.compile(r"(?:为什么|为何)\s*(.*?)\s*被?\s*(?:refer(?:red)?|转人工)", re.I),
)
CLAIM_ID = re.compile(r"(?<![A-Z0-9])CLM-[0-9]+(?![A-Z0-9-])", re.I)
WORKLIST = re.compile(r"^- \*\*Referred claims\*\* · (.+)$", re.M)
REASON_HEADING = "Recorded referral reasons\n\n"
REASON_ROW = re.compile(r"^- \*\*(CLM-[0-9]+)\*\* · ", re.M)
MARKDOWN = re.compile(r"([\\*\[\]<>_\x60~])")


def claim_ids(text: str) -> list[str]:
    return list(dict.fromkeys(CLAIM_ID.findall(text.upper())))


def previous_referrals(text: str) -> list[str]:
    if text.startswith(REASON_HEADING):
        return REASON_ROW.findall(text)
    if worklist := WORKLIST.search(text):
        return claim_ids(worklist[1])
    return []


def referral_answer(turn: TurnContext, query: str, previous: str) -> str | None:
    question = " ".join(query.split()).rstrip("?.!？。！ ")
    if not any(pattern.fullmatch(question) for pattern in QUESTIONS):
        return None
    ids = claim_ids(question) or previous_referrals(previous)
    if not ids:
        return "Which referred claims should I look up? Give me their claim IDs."
    inputs = {"referral_ids": ids}
    result = turn.card(
        "claim", "list_claims", inputs, lambda: turn.read("list_claims", inputs)
    )
    if isinstance(result, dict):
        return "I could not load the recorded reasons. Open the [Claims queue](#queue)."
    reasons = {row["claim_id"]: row["reason"] for row in result}
    lines = [
        f"- **{claim_id}** · {reason_text(reasons.get(claim_id))}" for claim_id in ids
    ]
    return REASON_HEADING + "\n".join(lines)


def reason_text(reason: str | None) -> str:
    if not reason:
        return "A current referral reason is unavailable."
    return MARKDOWN.sub(r"\\\1", " ".join(reason.split()))

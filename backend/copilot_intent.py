"""Translate explicit handler requests into bounded action permissions."""

import re
from dataclasses import dataclass

from undercover_core.copilot import ActivityGrant

MAX_CONCURRENCY = 25
MAX_NOTE = 1000
CLAIM_ID = re.compile(r"\bCLM-\d+\b", re.I)
POLITE = re.compile(r"^(?:please\s+|(?:can|could|would|will) you\s+)+", re.I)
RUN_QUEUE = re.compile(
    r"^(?:(?:start|run|launch)\s+(?:a\s+)?dispatch\b|"
    r"dispatch(?=\s*[.!?]*$|\s+(?:the\s+(?:claims|queue)|"
    r"(?:claims|queue|with|using|at|and)\b|-?\d+\s+agents?\b))|"
    r"(?:work|process|run|clear)\s+(?:the\s+)?(?:claims\s+)?queue\b)",
    re.I,
)
EVALUATE = re.compile(
    r"^(?:start|run|launch|evaluate)\b.*?\b"
    r"(?:evaluation|eval|held[- ]out|evaluation set)\b",
    re.I,
)
RETURN = re.compile(
    r"^send\s+(?:(?:the\s+)?(?:claim|decision)\s+)?(?:CLM-\d+\s+|it\s+|this\s+|that\s+)?back\b",
    re.I,
)
SIGN = re.compile(
    r"^(?:sign\s+off|approve\s+(?:this|that|the|another)\s+(?:held\s+)?(?:payment|payout))\b",
    re.I,
)
REPORT = re.compile(
    r"^(?:(?:are|were) we (?:meeting|hitting|passing)|"
    r"(?:check|assess|verify|report on)\b).*\bsuccess criteria\b",
    re.I,
)
REPORT_ZH = re.compile(r"我们达到了约定的试点成功标准吗[？?]?")
COUNT = re.compile(
    r"(?<![\w.,+-])(-?\d+(?:[.,]\d+)?)\s+(?:claim\s+)?agents?\b",
    re.I,
)
WAIT = re.compile(
    r"\b(?:and tell|when .*finish|and (?:report|summarize|show)|"
    r"what needs|how .*went|wait|results)\b",
    re.I,
)
NOTE = re.compile(
    r"(?:\b(?:with\s+)?(?:a\s+)?note\b\s*"
    r"(?:asking (?:the agent |it )?to\s+|saying\s+|to\s+)?[:\s]*|[:;]\s+)(.+)",
    re.I | re.S,
)


@dataclass(frozen=True)
class Intent:
    grant: ActivityGrant | None = None
    clarification: str | None = None

    def view(self) -> dict:
        return {
            "grant": self.grant.model_dump() if self.grant else None,
            "clarification": self.clarification,
        }


def claims_in(message: str) -> set[str]:
    return {match.upper() for match in CLAIM_ID.findall(message)}


def claim_intent(message: str, previous: str | None, *, sending_back: bool) -> Intent:
    targets = claims_in(message)
    another = bool(re.search(r"\b(?:another|different|other)\b", message, re.I))
    refers = bool(re.search(r"\b(?:it|this|that|another|same)\b", message, re.I))
    target = (
        next(iter(targets), None)
        if len(targets) == 1
        else (previous if not targets and refers else None)
    )
    if not target:
        return Intent(clarification="Which claim should I use? Give me its claim ID.")
    if not sending_back:
        return Intent(
            ActivityGrant(
                name="sign_off_claim", claim_id=target, another=another and not targets
            )
        )
    match = NOTE.search(message)
    note = match.group(1).strip() if match else ""
    if not note or len(note) > MAX_NOTE:
        return Intent(
            clarification="Give me the note to send back, up to 1,000 characters."
        )
    return Intent(ActivityGrant(name="send_back_claim", claim_id=target, note=note))


def requested(message: str, previous: str | None) -> Intent:
    request = POLITE.sub("", message.strip())
    if REPORT.search(request) or REPORT_ZH.fullmatch(request):
        return Intent(
            ActivityGrant(
                name="start_evaluation", dataset="held_out", wait=True, report=True
            )
        )
    if RETURN.search(request):
        return claim_intent(request, previous, sending_back=True)
    if SIGN.search(request):
        return claim_intent(request, previous, sending_back=False)
    return run_intent(request)


def run_intent(request: str) -> Intent:
    dispatch, evaluation = (
        bool(RUN_QUEUE.search(request)),
        bool(EVALUATE.search(request)),
    )
    if not dispatch and not evaluation:
        return Intent()
    if dispatch and re.search(
        r"\band\s+(?:run|start|launch)\b.*?\beval", request, re.I
    ):
        return Intent(clarification="Choose a dispatch or an evaluation for this turn.")
    number = COUNT.search(request)
    concurrency = None
    if number:
        value = number.group(1).lstrip("0") or "0"
        if len(value) > len(str(MAX_CONCURRENCY)) or not value.isdecimal():
            return Intent(clarification="Choose 1 to 25 claim agents.")
        concurrency = int(value)
        if not 1 <= concurrency <= MAX_CONCURRENCY:
            return Intent(clarification="Choose 1 to 25 claim agents.")
    return Intent(
        ActivityGrant(
            name="start_dispatch" if dispatch else "start_evaluation",
            concurrency=concurrency,
            wait=bool(WAIT.search(request)),
            dataset="held_out"
            if re.search(r"\bheld[- ]out\b", request, re.I)
            else "evaluation",
            tiny=bool(re.search(r"\b(?:tiny|(?:five|5)\s+claims)\b", request, re.I)),
        )
    )

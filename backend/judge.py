"""Grade decision explanations through the OpenRouter Decisions API."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from typing import TypedDict

import httpx
from openrouter import OpenRouter
from openrouter.components import (
    DecisionsNoulAnswer,
    DecisionsScoreAnswer,
    QuestionsTypedDict,
)
from openrouter.errors import OpenRouterError

from agent.model_choice import free_model

logger = logging.getLogger(__name__)
GRADES = "FCBA"
QUESTIONS: dict[str, QuestionsTypedDict] = {
    "grade": {
        "type": "score",
        "instructions": "Grade how well agent.rationale explains the same decision as "
        "handler.reason and handler.reference.",
        "criteria": [
            "F: Different grounds or contradicts the handler's reason.",
            "C: Partly the same, with a ground or section missing, or adds a ground.",
            "B: The same grounds and policy section.",
            "A: The same grounds and section, expressed more clearly and "
            "concisely with figures and no jargon.",
        ],
    },
    "same_grounds": {
        "type": "noul",
        "instructions": "The agent's rationale gives the same main grounds as the "
        "handler's reason.",
    },
    "same_section": {
        "type": "noul",
        "instructions": "The rationale refers to the same policy section as the "
        "handler's reference.",
    },
}


class Grade(TypedDict):
    grade: float | None
    letter: str | None
    same_grounds: float | None
    same_section: float | None
    judge_cost: float


@cache
def endpoint() -> str:
    return os.environ.get("UNDERCOVER_JUDGE_URL", "https://openrouter.ai").rstrip("/")


def grade(item: dict) -> Grade:
    with OpenRouter(api_key=os.environ["OPENROUTER_API_KEY"]) as client:
        response = client.alpha.decisions.create(
            server_url=endpoint(),
            model="typesafe/jev-1.13",
            timeout_ms=10_000,
            retries=None,
            questions=QUESTIONS,
            state={
                "handler": {
                    "decision": item["handler_outcome"],
                    "reason": item["handler_reason"],
                    "reference": item["handler_reference"],
                },
                "agent": {
                    "decision": item["outcome"],
                    "rationale": item["reason"],
                    "section": item["section"],
                },
            },
        )
    answers = response.answers
    score, grounds, section = (
        answers.get(name) for name in ("grade", "same_grounds", "same_section")
    )
    cost = response.usage.cost or 0
    if not (
        isinstance(score, DecisionsScoreAnswer)
        and isinstance(grounds, DecisionsNoulAnswer)
        and isinstance(section, DecisionsNoulAnswer)
        and (probabilities := score.probabilities)
        and all(level in {"0", "1", "2", "3"} for level in probabilities)
    ):
        return empty(cost=cost)
    likely = max(probabilities, key=probabilities.__getitem__)
    return Grade(
        grade=score.score,
        letter=GRADES[int(likely)],
        same_grounds=grounds.noul,
        same_section=section.noul,
        judge_cost=cost,
    )


def empty(*, undecided: bool = False, cost: float = 0) -> Grade:
    return Grade(
        grade=0.0 if undecided else None,
        letter="F" if undecided else None,
        same_grounds=None,
        same_section=None,
        judge_cost=cost,
    )


def grade_batch(items: list[dict], model: str) -> list[Grade]:
    if free_model(model):
        return [empty() for _ in items]
    with ThreadPoolExecutor(max_workers=max(1, len(items))) as pool:
        return list(pool.map(grade_one, items))


def grade_one(item: dict) -> Grade:
    if item["outcome"] is None:
        return empty(undecided=True)
    if not os.getenv("OPENROUTER_API_KEY"):
        return empty()
    try:
        return grade(item)
    except (OpenRouterError, httpx.HTTPError, ValueError) as exc:
        logger.warning(
            "Evaluation judge could not grade a claim (%s).", type(exc).__name__
        )
        return empty()

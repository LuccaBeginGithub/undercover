"""Run a round's full-set evaluations through the claim dispatcher."""

from collections.abc import Callable
from contextvars import Context
from uuid import uuid4

from agent.improver_client import ImproverClient
from undercover_core.contracts import RunStart

Evaluate = Callable[[str, RunStart, int, str], bool]
REQUIRED = (("evaluation", 1), ("held_out", 2))


def evaluate_version(
    api: ImproverClient, execute: Evaluate, version: int, *, baseline: bool
) -> bool:
    state = api.status()
    prior = state["baseline_runs"] if baseline else {}
    progress = sum(min(count, prior.get(dataset, 0)) for dataset, count in REQUIRED)
    for dataset, count in REQUIRED:
        for _ in range(prior.get(dataset, 0), count):
            if not api.allowed(
                "check-budget", {"version": version, "dataset": dataset}
            ):
                return False
            progress += 1
            api.progress("baseline" if baseline else "evaluating", progress)
            spec = RunStart.model_validate(
                {
                    "dataset": dataset,
                    "tiny": False,
                    "concurrency": state["settings"]["concurrency"],
                }
            )
            if not Context().run(execute, str(uuid4()), spec, version, state["id"]):
                return False
    return True

"""Private worker credentials carried outside tool inputs."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

EXECUTION_HEADER = "X-UnderCover-Execution"
CLAIM_WORK_HEADER = "X-UnderCover-Claim-Work"


@dataclass(frozen=True)
class WorkIdentity:
    execution: str | None = None
    claim_work: str | None = None
    service_request: bool = False

    def headers(self) -> dict[str, str]:
        result = {}
        if self.execution:
            result[EXECUTION_HEADER] = self.execution
        if self.claim_work:
            result[CLAIM_WORK_HEADER] = self.claim_work
        return result


identity = ContextVar[WorkIdentity | None]("work_identity", default=None)
NO_WORK = WorkIdentity()


def current_work() -> WorkIdentity:
    return identity.get() or NO_WORK


@contextmanager
def working_as(worker: WorkIdentity):
    position = identity.set(worker)
    try:
        yield
    finally:
        identity.reset(position)

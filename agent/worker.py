"""Run accepted dispatcher, improvement and claim assignments."""

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from threading import BoundedSemaphore, Event, Lock
from typing import Literal

import httpx
from fastapi import HTTPException
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import checkpoints, dispatcher, improver, main
from agent.heartbeat import Heartbeats
from agent.memory import CustomerMemory
from undercover_core.activity import ToolEvent
from undercover_core.contracts import RunStart
from undercover_core.work_identity import WorkIdentity, identity

logger = logging.getLogger(__name__)
CLAIM_WORKERS = 4


def admitted(response: httpx.Response) -> dict:
    if response.is_error:
        raise HTTPException(
            response.status_code, response.json().get("detail", "Work refused.")
        )
    return response.json()


class Worker:
    def __init__(
        self,
        saver: Callable[[], BaseCheckpointSaver],
        memory: CustomerMemory | None = None,
    ):
        self.saver = saver
        self.memory = memory
        self.run_worker = ThreadPoolExecutor(max_workers=1)
        self.claim_workers = ThreadPoolExecutor(max_workers=CLAIM_WORKERS)
        self.claim_slots = BoundedSemaphore(CLAIM_WORKERS)
        self.stop = Event()
        self.heartbeats = Heartbeats()
        self.jobs: set[Future[None]] = set()
        self.jobs_lock = Lock()

    def close(self) -> None:
        self.stop.set()
        self.run_worker.shutdown()
        self.claim_workers.shutdown()
        self.heartbeats.close()

    def busy(self) -> bool:
        with self.jobs_lock:
            return any(not job.done() for job in self.jobs)

    def submit(self, executor: ThreadPoolExecutor, job: Callable[[], None]) -> None:
        with self.jobs_lock:
            self.jobs = {future for future in self.jobs if not future.done()}
            self.jobs.add(executor.submit(job))

    def submit_registered(self, run_id: str) -> None:
        with main.backend() as client:
            assignment = admitted(
                client.post(f"/api/agent/runs/{run_id}/accept", timeout=5)
            )
        self.submit(self.run_worker, partial(self.run_registered, run_id, assignment))

    def run_registered(self, run_id: str, assignment: dict) -> None:
        execution = assignment["execution_id"]
        with self.heartbeats.track(
            execution, f"/api/agent/executions/{execution}/heartbeat", {}
        ):
            self.dispatch(
                run_id,
                RunStart.model_validate(assignment),
                assignment["claims"],
                execution,
            )

    def dispatch(
        self, run_id: str, spec: RunStart, claims: list[str], execution: str
    ) -> bool:
        stopped = True
        try:
            dispatcher.dispatch(
                lambda: claims,
                partial(self.work_claim, execution=execution),
                run_id,
                spec.concurrency,
            )
            stopped = self.stop.is_set()
        except Exception:
            logger.exception("Run %s stopped.", run_id)
        try:
            return not self.finish_run(
                run_id, stopped, spec.dataset != "queue", execution
            )
        except httpx.HTTPError:
            logger.exception("Run %s could not report its completion.", run_id)
            return False

    def evaluate(
        self,
        run_id: str,
        spec: RunStart,
        version: int,
        round_id: str,
        *,
        execution: str,
    ) -> bool:
        name, effort = main.model_settings()
        with main.backend() as client:
            client.headers.update(WorkIdentity(execution).headers())
            registered = client.post(
                "/api/agent/runs",
                json={
                    **spec.model_dump(),
                    "run_id": run_id,
                    "model": name,
                    "reasoning_effort": effort,
                    "skip_claims": [],
                    "version": version,
                    "round_id": round_id,
                },
            )
            registered.raise_for_status()
            claims = registered.json()["claims"]
        return self.dispatch(run_id, spec, claims, execution)

    def submit_round(
        self,
        round_id: str,
        operation: Literal["work_round", "recover_round", "carry_round_on"],
        proposal_id: str | None = None,
    ) -> None:
        recovering = operation == "recover_round"
        if recovering and not improver.can_resume_evaluation(self.saver(), round_id):
            raise HTTPException(409, "No saved evaluation read timeout can be resumed.")
        with main.backend() as client:
            assignment = admitted(
                client.post(
                    f"/api/improver/{round_id}/accept",
                    json={"operation": operation, "proposal_id": proposal_id},
                    timeout=5,
                )
            )
        self.submit(
            self.run_worker,
            partial(self.run_improvement, round_id, assignment, recovering),
        )

    def run_improvement(
        self, round_id: str, assignment: dict, recovering: bool
    ) -> None:
        execution = assignment["execution_id"]
        token = identity.set(WorkIdentity(execution=execution))
        try:
            with self.heartbeats.track(
                execution, f"/api/agent/executions/{execution}/heartbeat", {}
            ):
                improver.run(
                    round_id,
                    partial(self.evaluate, execution=execution),
                    checkpoints.owned(self.saver(), WorkIdentity(execution=execution)),
                    assignment["review"],
                    resume_evaluation=recovering,
                )
        finally:
            identity.reset(token)

    def finish_run(
        self, run_id: str, stopped: bool, evaluation: bool, execution: str
    ) -> bool:
        with main.backend() as client:
            client.headers.update(WorkIdentity(execution).headers())
            if evaluation:
                self.clear_evaluation(client, run_id, execution)
            response = client.post(
                f"/api/agent/runs/{run_id}/finish", json={"stopped": stopped}
            )
            response.raise_for_status()
            return bool(response.json()["stopped"])

    def clear_evaluation(
        self, client: httpx.Client, run_id: str, execution: str
    ) -> None:
        path = f"/api/agent/runs/{run_id}"
        response = client.get(f"{path}/checkpoints")
        response.raise_for_status()
        saver = checkpoints.owned(self.saver(), WorkIdentity(execution=execution))
        for thread in response.json():
            saver.delete_thread(thread)
        client.post(f"{path}/clear-reviews").raise_for_status()

    def wake_claim(self, claim_id: str, *, handler_answer: bool = False) -> None:
        if not self.claim_slots.acquire(blocking=False):
            raise HTTPException(409, "All individual claim workers are busy.")
        try:
            with main.backend() as client:
                path = f"/api/agent/claims/{claim_id}"
                if handler_answer:
                    response = client.post(f"{path}/resume", timeout=5)
                else:
                    response = client.post(
                        f"{path}/work", json={"run_id": None}, timeout=5
                    )
                ticket = admitted(response)
            if ticket is None:
                raise HTTPException(
                    409, "This claim is already owned or cannot be reviewed."
                )
            if ticket["paid"] and not self.saver().get_tuple(
                {"configurable": {"thread_id": ticket["thread_id"]}}
            ):
                with main.backend() as client:
                    client.post(
                        f"{path}/release", json={"work_id": ticket["work_id"]}
                    ).raise_for_status()
                raise HTTPException(
                    409, "This claim has no saved checkpoint to resume."
                )
            self.submit(
                self.claim_workers, partial(self.run_standalone, claim_id, ticket)
            )
        except BaseException:
            self.claim_slots.release()
            raise

    def run_standalone(self, claim_id: str, ticket: dict) -> None:
        try:
            with main.backend() as client:
                self.track_claim(client, claim_id, None, ticket)
        except Exception:
            logger.exception("Claim %s remains available for recovery.", claim_id)
        finally:
            self.claim_slots.release()

    def work_claim(self, claim_id: str, run_id: str, *, execution: str) -> None:
        if self.stop.is_set():
            return
        if self.run_claim(claim_id, run_id, execution) == "waiting":
            self.run_claim(claim_id, run_id, execution)

    def run_claim(self, claim_id: str, run_id: str, execution: str) -> str | None:
        with main.backend() as client:
            client.headers.update(WorkIdentity(execution).headers())
            path = f"/api/agent/claims/{claim_id}"
            response = client.post(f"{path}/work", json={"run_id": run_id})
            response.raise_for_status()
            ticket = response.json()
            if ticket is None:
                return None
            return self.track_claim(client, claim_id, run_id, ticket)

    def track_claim(
        self, client: httpx.Client, claim_id: str, run_id: str | None, ticket: dict
    ) -> str:
        work_id = ticket["work_id"]
        execution = ticket.get("execution_id")
        client.headers.update(WorkIdentity(execution, work_id).headers())
        if run_id:
            return self.execute_claim(client, claim_id, run_id, ticket)
        path = f"/api/agent/claims/{claim_id}/lease"
        with self.heartbeats.track(work_id, path, {"work_id": work_id}):
            return self.execute_claim(client, claim_id, run_id, ticket)

    def execute_claim(
        self, client: httpx.Client, claim_id: str, run_id: str | None, ticket: dict
    ) -> str:
        thread_id, work_id = ticket["thread_id"], ticket["work_id"]
        path = f"/api/agent/claims/{claim_id}"

        def activity(message: str) -> None:
            client.post(
                f"{path}/activity", json={"message": message}
            ).raise_for_status()

        def tool_activity(event: ToolEvent) -> None:
            client.post(
                f"{path}/tool-activity", json=event.model_dump(mode="json")
            ).raise_for_status()

        failed = False
        worker = WorkIdentity(ticket.get("execution_id"), work_id)
        saver = checkpoints.owned(self.saver(), worker)
        try:
            try:
                main.run(
                    claim_id,
                    thread_id,
                    on_step=activity,
                    saved=main.SavedReview(
                        saver,
                        None,
                        run_id,
                        work_id,
                        ticket.get("configuration"),
                        ticket.get("round_id"),
                        on_event=tool_activity,
                        memory=self.memory,
                        evaluation=ticket["evaluation"],
                        revision=ticket["revision"],
                        budget=ticket["budget"],
                        worker=worker,
                    ),
                )
            finally:
                client.post(
                    f"/api/agent/work-slices/{work_id}/finish"
                ).raise_for_status()
        except dispatcher.TRANSIENT_ERRORS:
            client.post(f"{path}/release", json={"work_id": work_id}).raise_for_status()
            raise
        except Exception as exc:
            logger.warning("Review %s failed (%s).", thread_id, type(exc).__name__)
            failed = True
        checkpoint = saver.get_tuple({"configurable": {"thread_id": thread_id}})
        paused = bool(
            checkpoint
            and any(
                write[1] == "__interrupt__" for write in checkpoint.pending_writes or []
            )
        )
        response = client.post(
            f"{path}/finish",
            json={
                "thread_id": thread_id,
                "failed": failed,
                "work_id": work_id,
                "paused": paused,
            },
        )
        response.raise_for_status()
        return response.json()["status"]

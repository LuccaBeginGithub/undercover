"""Run the claim harness for dispatches and standalone resumes."""

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event, Lock
from uuid import uuid4

import httpx
from fastapi import HTTPException
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import dispatcher, improver, main
from agent.heartbeat import Heartbeats
from agent.improver_client import ImproverClient
from agent.memory import CustomerMemory
from undercover_core.activity import ToolEvent
from undercover_core.contracts import RunStart

logger = logging.getLogger(__name__)


class Worker:
    def __init__(
        self,
        saver: Callable[[], BaseCheckpointSaver],
        memory: CustomerMemory | None = None,
    ):
        self.saver = saver
        self.memory = memory
        self.run_worker = ThreadPoolExecutor(max_workers=1)
        self.claim_workers = ThreadPoolExecutor(max_workers=4)
        self.lock = Lock()
        self.stop = Event()
        self.ready = Event()
        self.running: str | None = None
        self.heartbeats = Heartbeats()
        self.claim_jobs: set[Future[None]] = set()

    def busy(self) -> bool:
        with self.lock:
            return bool(self.running or any(not job.done() for job in self.claim_jobs))

    def submit_registered(self, run_id: str) -> None:
        with self.lock:
            if self.running:
                raise HTTPException(409, f"{self.running} is already running.")
            with main.backend() as client:
                response = client.get(f"/api/agent/runs/{run_id}/assignment")
                if response.is_error:
                    raise HTTPException(response.status_code, response.json()["detail"])
                assignment = response.json()
            self.running = (
                "A dispatch" if assignment["dataset"] == "queue" else "An evaluation"
            )
            self.run_worker.submit(self.run_registered, run_id, assignment)

    def run_registered(self, run_id: str, assignment: dict) -> None:
        stopped = True
        try:
            dispatcher.dispatch(
                lambda: assignment["claims"],
                self.work_claim,
                run_id,
                assignment["concurrency"],
            )
            stopped = self.stop.is_set()
        except Exception:
            logger.exception("Run %s stopped.", run_id)
        finally:
            try:
                self.finish_run(
                    run_id, stopped, evaluation=assignment["dataset"] != "queue"
                )
            finally:
                with self.lock:
                    self.running = None

    def submit_round(
        self, round_id: str, proposal_id: str | None = None, *, recover: bool = False
    ) -> None:
        with self.lock:
            if self.running:
                raise HTTPException(409, f"{self.running} is already running.")
            with main.backend() as client:
                state = ImproverClient(client, round_id).status()
            if state["status"] in {
                "stopped",
                "finished",
                "waiting_change",
                "waiting_recipe",
            }:
                raise HTTPException(409, "This round cannot run in its current state.")
            review = None
            if proposal_id is not None:
                if (
                    not state.get("reviews")
                    or state["reviews"][-1].get("id") != proposal_id
                ):
                    raise HTTPException(409, "This proposal has no saved review.")
                entry = state["reviews"][-1]
                review = {
                    "approved": entry["approved"],
                    "reason": entry["review_reason"],
                }
            self.running = "An improvement round"
            self.run_worker.submit(
                self.run_improvement, round_id, review, resume_evaluation=recover
            )

    def close(self) -> None:
        self.stop.set()
        self.run_worker.shutdown(cancel_futures=True)
        self.claim_workers.shutdown(cancel_futures=True)
        self.heartbeats.close()

    def start(self, spec: RunStart) -> str:
        with self.lock:
            if self.running:
                raise HTTPException(409, f"{self.running} is already running.")
            if not self.ready.is_set():
                raise HTTPException(
                    503, "The agent service is starting. Try again shortly."
                )
            self.running = {
                "queue": "A dispatch",
                "evaluation": "An evaluation",
                "held_out": "An evaluation",
            }[spec.dataset]
            run_id = str(uuid4())
            self.run_worker.submit(self.run, run_id, spec, [])
        return run_id

    def run(self, run_id: str, spec: RunStart, skipped: list[str]) -> None:
        try:
            self.execute(run_id, spec, skipped)
        finally:
            with self.lock:
                self.running = None

    def evaluate(
        self, run_id: str, spec: RunStart, version: int, round_id: str
    ) -> bool:
        return self.execute(run_id, spec, [], version=version, round_id=round_id)

    def execute(
        self,
        run_id: str,
        spec: RunStart,
        skipped: list[str],
        *,
        version: int | None = None,
        round_id: str | None = None,
    ) -> bool:
        stopped = True
        registered = False
        try:
            with main.backend() as client:
                ids = self.register(
                    client,
                    run_id,
                    spec,
                    {"skip_claims": skipped, "version": version, "round_id": round_id},
                )
                registered = True
                dispatcher.dispatch(
                    lambda: ids, self.work_claim, run_id, spec.concurrency
                )
                stopped = self.stop.is_set()
        except Exception:
            logger.exception("Run %s stopped.", run_id)
        finally:
            if registered:
                stopped = self.finish_run(
                    run_id, stopped, evaluation=spec.dataset != "queue"
                )
        return not stopped

    def improvement(
        self, handler_id: str, round_id: str | None = None, review: dict | None = None
    ) -> str:
        with self.lock:
            if self.running:
                raise HTTPException(409, f"{self.running} is already running.")
            if not self.ready.is_set():
                raise HTTPException(503, "The agent service is starting.")
            identifier = round_id or str(uuid4())
            try:
                with main.backend() as client:
                    api = ImproverClient(client, identifier)
                    if review is None:
                        api.request("open", {"handler_id": handler_id})
                    else:
                        api.request("resolve", {**review, "handler_id": handler_id})
            except httpx.HTTPStatusError as exc:
                raise HTTPException(
                    exc.response.status_code, exc.response.json()["detail"]
                ) from exc
            self.running = "An improvement round"
            self.run_worker.submit(self.run_improvement, identifier, review)
            return identifier

    def resume_improvement(self, round_id: str, handler_id: str) -> str:
        with self.lock:
            if self.running:
                raise HTTPException(409, f"{self.running} is already running.")
            if not self.ready.is_set():
                raise HTTPException(503, "The agent service is starting.")
            if not improver.can_resume_evaluation(self.saver(), round_id):
                raise HTTPException(
                    409, "No saved evaluation read timeout can be resumed."
                )
            with main.backend() as client:
                api = ImproverClient(client, round_id)
                try:
                    api.request("resume", {"handler_id": handler_id})
                except httpx.HTTPStatusError as exc:
                    raise HTTPException(
                        exc.response.status_code, exc.response.json()["detail"]
                    ) from exc
            self.running = "An improvement round"
            self.run_worker.submit(
                self.run_improvement, round_id, None, resume_evaluation=True
            )
        return round_id

    def run_improvement(
        self, round_id: str, review: dict | None, *, resume_evaluation: bool = False
    ) -> None:
        try:
            improver.run(
                round_id,
                self.evaluate,
                self.saver(),
                review,
                resume_evaluation=resume_evaluation,
            )
        finally:
            with self.lock:
                self.running = None

    def register(
        self,
        client: httpx.Client,
        run_id: str,
        spec: RunStart,
        fields: dict,
    ) -> list[str]:
        name, effort = main.model_settings()
        response = client.post(
            "/api/agent/runs",
            json={
                **spec.model_dump(),
                "run_id": run_id,
                "model": name,
                "reasoning_effort": effort,
                **fields,
            },
        )
        response.raise_for_status()
        return response.json()["claims"]

    def finish_run(self, run_id: str, stopped: bool, *, evaluation: bool) -> bool:
        with main.backend() as client:
            if evaluation:
                self.clear_evaluation(client, run_id)
            response = client.post(
                f"/api/agent/runs/{run_id}/finish", json={"stopped": stopped}
            )
            response.raise_for_status()
            return bool(response.json().get("stopped", stopped))

    def clear_evaluation(self, client: httpx.Client, run_id: str) -> None:
        path = f"/api/agent/runs/{run_id}"
        response = client.get(f"{path}/checkpoints")
        response.raise_for_status()
        saver = self.saver()
        for thread in response.json():
            saver.delete_thread(thread)
        client.post(f"{path}/clear-reviews").raise_for_status()

    def wake_claim(self, claim_id: str) -> None:
        with self.lock:
            self.claim_jobs = {job for job in self.claim_jobs if not job.done()}
            self.claim_jobs.add(
                self.claim_workers.submit(self.run_standalone, claim_id)
            )

    def resume_claim(self, claim_id: str) -> None:
        with main.backend() as client:
            response = client.get(f"/api/agent/claims/{claim_id}/resume")
            if response.is_error:
                raise HTTPException(response.status_code, response.json()["detail"])
        self.wake_claim(claim_id)

    def run_standalone(self, claim_id: str) -> None:
        try:
            self.run_claim(claim_id, None)
        except Exception:
            logger.exception("Claim %s remains available for recovery.", claim_id)

    def work_claim(self, claim_id: str, run_id: str) -> None:
        if not self.stop.is_set() and self.run_claim(claim_id, run_id) == "waiting":
            self.run_claim(claim_id, run_id)

    def run_claim(self, claim_id: str, run_id: str | None) -> str | None:
        with main.backend() as client:
            path = f"/api/agent/claims/{claim_id}"
            response = client.post(f"{path}/work", json={"run_id": run_id})
            response.raise_for_status()
            ticket = response.json()
            if ticket is None:
                return None
            work_id = ticket["work_id"]
            with self.heartbeats.track(work_id, f"{path}/lease", {"work_id": work_id}):
                return self.execute_claim(client, claim_id, run_id, ticket)

    def execute_claim(
        self,
        client: httpx.Client,
        claim_id: str,
        run_id: str | None,
        ticket: dict,
    ) -> str:
        thread_id, work_id = ticket["thread_id"], ticket["work_id"]
        path = f"/api/agent/claims/{claim_id}"

        def activity(message: str) -> None:
            client.post(
                f"{path}/activity", json={"message": message}
            ).raise_for_status()

        def tool_activity(event: ToolEvent) -> None:
            client.post(
                f"{path}/tool-activity",
                json=event.model_dump(mode="json"),
            ).raise_for_status()

        failed = False
        saver = self.saver()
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
                    evaluation=ticket.get("evaluation", False),
                    revision=ticket["revision"],
                    budget=ticket["budget"],
                ),
            )
        except dispatcher.TRANSIENT_ERRORS:
            client.post(f"{path}/release", json={"work_id": work_id}).raise_for_status()
            raise
        except Exception as exc:
            logger.warning("Review %s failed (%s).", thread_id, type(exc).__name__)
            failed = True
        finally:
            client.post(f"/api/agent/work-slices/{work_id}/finish").raise_for_status()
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

    def recover_on_startup(self) -> None:
        while not self.stop.is_set():
            try:
                self.recover()
                return
            except httpx.TransportError:
                self.stop.wait(0.5)

    def recover(self) -> None:
        with main.backend() as client:
            response = client.post("/api/agent/runs/stop-running")
            response.raise_for_status()
            for run_id in response.json()["evaluations"]:
                self.clear_evaluation(client, run_id)
            client.post("/api/improver/recover").raise_for_status()
        self.ready.set()

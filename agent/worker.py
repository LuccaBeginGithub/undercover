"""Run the claim harness for dispatches and standalone resumes."""

import logging
from _thread import LockType
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from uuid import uuid4

import httpx
from fastapi import HTTPException
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import dispatcher, main
from backend.runs import RunStart

logger = logging.getLogger(__name__)


class Worker:
    def __init__(self, saver: Callable[[], BaseCheckpointSaver]):
        self.saver = saver
        self.run_worker = ThreadPoolExecutor(max_workers=1)
        self.claim_workers = ThreadPoolExecutor(max_workers=4)
        self.claim_locks: dict[str, LockType] = {}
        self.scheduled: set[str] = set()
        self.lock = Lock()
        self.stop = Event()
        self.ready = Event()
        self.running = False

    def close(self) -> None:
        self.stop.set()
        self.run_worker.shutdown(cancel_futures=True)
        self.claim_workers.shutdown(cancel_futures=True)

    def start(self, spec: RunStart) -> str:
        with self.lock:
            if self.running:
                raise HTTPException(409, "A dispatch or evaluation is already running.")
            if not self.ready.is_set():
                raise HTTPException(
                    503, "The agent service is starting. Try again shortly."
                )
            self.running = True
            run_id = str(uuid4())
            self.run_worker.submit(self.run, run_id, spec, sorted(self.scheduled))
        return run_id

    def run(self, run_id: str, spec: RunStart, skipped: list[str]) -> None:
        stopped = True
        try:
            with main.backend() as client:
                ids = self.register(client, run_id, spec, skipped)
                dispatcher.dispatch(
                    lambda: ids, self.work_claim, run_id, spec.concurrency
                )
                stopped = self.stop.is_set()
        except Exception:
            logger.exception("Run %s stopped.", run_id)
        finally:
            try:
                self.finish_run(run_id, stopped, evaluation=spec.dataset != "queue")
            finally:
                with self.lock:
                    self.running = False

    def register(
        self,
        client: httpx.Client,
        run_id: str,
        spec: RunStart,
        skipped: list[str],
    ) -> list[str]:
        name, effort = main.model_settings()
        response = client.post(
            "/api/agent/runs",
            json={
                **spec.model_dump(),
                "run_id": run_id,
                "model": name,
                "reasoning_effort": effort,
                "skip_claims": skipped,
            },
        )
        response.raise_for_status()
        return response.json()["claims"]

    def finish_run(self, run_id: str, stopped: bool, *, evaluation: bool) -> None:
        with main.backend() as client:
            if evaluation:
                self.clear_evaluation(client, run_id)
            client.post(
                f"/api/agent/runs/{run_id}/finish", json={"stopped": stopped}
            ).raise_for_status()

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
            if claim_id in self.scheduled:
                return
            self.scheduled.add(claim_id)
            self.claim_workers.submit(self.run_standalone, claim_id)

    def run_standalone(self, claim_id: str) -> None:
        try:
            with self.claim_lock(claim_id):
                self.run_claim(claim_id, None)
        except Exception:
            logger.exception("Claim %s remains available for recovery.", claim_id)
        finally:
            with self.lock:
                self.scheduled.remove(claim_id)

    def claim_lock(self, claim_id: str) -> LockType:
        with self.lock:
            return self.claim_locks.setdefault(claim_id, Lock())

    def work_claim(self, claim_id: str, run_id: str) -> None:
        lock = self.claim_lock(claim_id)
        if self.stop.is_set() or not lock.acquire(blocking=False):
            return
        try:
            if self.run_claim(claim_id, run_id) == "waiting":
                self.run_claim(claim_id, run_id)
        finally:
            lock.release()

    def run_claim(self, claim_id: str, run_id: str | None) -> str | None:
        with main.backend() as client:
            path = f"/api/agent/claims/{claim_id}"
            response = client.post(f"{path}/work", json={"run_id": run_id})
            response.raise_for_status()
            ticket = response.json()
            if ticket is None:
                return None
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

        failed = False
        try:
            main.run(
                claim_id,
                thread_id,
                on_step=activity,
                saved=main.SavedReview(
                    self.saver(),
                    ticket["signoff"],
                    run_id,
                    work_id,
                ),
            )
        except dispatcher.TRANSIENT_ERRORS:
            raise
        except Exception as exc:
            logger.warning("Review %s failed (%s).", thread_id, type(exc).__name__)
            failed = True
        finally:
            client.post(f"/api/agent/work-slices/{work_id}/finish").raise_for_status()
        response = client.post(
            f"{path}/finish", json={"thread_id": thread_id, "failed": failed}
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
            response = client.get("/api/agent/signed-work")
            response.raise_for_status()
            for claim_id in response.json():
                self.wake_claim(claim_id)
        self.ready.set()

"""Execute work reserved by the backend, including saved attempts."""

import logging
from _thread import LockType
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

import httpx
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import main, queue

logger = logging.getLogger(__name__)


class Worker:
    def __init__(self, saver: BaseCheckpointSaver):
        self.saver = saver
        self.queue_worker = ThreadPoolExecutor(max_workers=1)
        self.claim_workers = ThreadPoolExecutor(max_workers=4)
        self.claim_locks: dict[str, LockType] = {}
        self.lock = Lock()
        self.stop = Event()

    def close(self) -> None:
        self.stop.set()
        self.queue_worker.shutdown(cancel_futures=True)
        self.claim_workers.shutdown(cancel_futures=True)

    def wake(self) -> None:
        self.queue_worker.submit(self.recover)

    def wake_claim(self, claim_id: str) -> None:
        self.claim_workers.submit(self.run_claim, claim_id)

    def claim_lock(self, claim_id: str) -> LockType:
        with self.lock:
            return self.claim_locks.setdefault(claim_id, Lock())

    def run_claim(self, claim_id: str, thread_id: str | None = None) -> dict:
        with self.claim_lock(claim_id), main.backend() as client:
            path = f"/api/agent/claims/{claim_id}"
            response = client.get(f"{path}/work")
            response.raise_for_status()
            pending = response.json()
            if not pending or (thread_id and pending[0]["thread_id"] != thread_id):
                return {"claim_id": claim_id, "result": "Review already handled."}
            return self.execute_claim(client, path, pending[0])

    def execute_claim(self, client: httpx.Client, path: str, ticket: dict) -> dict:
        claim_id, thread_id = ticket["claim_id"], ticket["thread_id"]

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
                saved=main.SavedReview(self.saver, ticket.get("signoff")),
            )
        except Exception as exc:
            logger.warning("Review %s failed (%s).", thread_id, type(exc).__name__)
            failed = True
        response = client.post(
            f"{path}/finish", json={"thread_id": thread_id, "failed": failed}
        )
        response.raise_for_status()
        return response.json()

    def recover(self) -> None:
        with main.backend() as client:
            work = client.get("/api/agent/work")
            work.raise_for_status()
            for item in work.json()["claims"]:
                if self.stop.is_set():
                    return
                self.run_claim(item["claim_id"], item["thread_id"])
            response = client.post("/api/agent/queue/resume")
            response.raise_for_status()
            if (saved := response.json()) and not self.stop.is_set():
                self.run_queue(client, saved)

    def run_queue(self, client: httpx.Client, saved: dict) -> None:
        run_id = saved["run_id"]
        interrupted = True
        try:
            for item in saved["items"]:
                if item["state"] == "todo":
                    self.work_planned_item(client, run_id, item["claim_id"])
            response = client.get(f"/api/queue-review/runs/{run_id}/remaining")
            response.raise_for_status()
            if not response.json()["complete"]:
                queue.run(
                    run_id, saved["total"], self.run_claim, saved_items=saved["items"]
                )
            interrupted = False
        except Exception as exc:
            logger.warning("Queue review %s stopped (%s).", run_id, type(exc).__name__)
        client.post(
            f"/api/agent/runs/{run_id}/finish", json={"interrupted": interrupted}
        ).raise_for_status()

    def work_planned_item(
        self, client: httpx.Client, run_id: str, claim_id: str
    ) -> None:
        response = client.post(
            f"/api/queue-review/runs/{run_id}/work", json={"claim_id": claim_id}
        )
        response.raise_for_status()
        self.run_claim(claim_id, response.json()["thread_id"])

    def recover_on_startup(self) -> None:
        while not self.stop.is_set():
            try:
                self.recover()
                return
            except httpx.TransportError:
                self.stop.wait(0.5)

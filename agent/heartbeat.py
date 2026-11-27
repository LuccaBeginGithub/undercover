"""Renew durable work reservations outside the model executor."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from http import HTTPStatus
from threading import Event, Lock, Thread

import httpx

from agent import main

logger = logging.getLogger(__name__)


class Heartbeats:
    def __init__(self):
        self.active: dict[str, tuple[str, dict]] = {}
        self.lock = Lock()
        self.stop = Event()
        self.thread = Thread(target=self.run, name="agent-heartbeats")
        self.thread.start()

    @contextmanager
    def track(self, key: str, path: str, payload: dict) -> Iterator[None]:
        with self.lock:
            self.active[key] = (path, payload)
        try:
            yield
        finally:
            with self.lock:
                self.active.pop(key, None)

    def run(self) -> None:
        with main.backend() as client:
            while not self.stop.wait(60):
                with self.lock:
                    active = list(self.active.items())
                for key, (path, payload) in active:
                    self.renew(client, key, path, payload)

    def renew(self, client: httpx.Client, key: str, path: str, payload: dict) -> None:
        try:
            response = client.post(path, json=payload, timeout=3)
            if response.status_code == HTTPStatus.CONFLICT:
                with self.lock:
                    self.active.pop(key, None)
            else:
                response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("Could not renew work %s (%s).", key, type(exc).__name__)

    def close(self) -> None:
        self.stop.set()
        self.thread.join()

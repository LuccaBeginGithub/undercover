"""Backend operations reserved for the improver."""

import logging

import httpx

logger = logging.getLogger(__name__)


class ImproverClient:
    def __init__(self, client: httpx.Client, round_id: str):
        self.client = client
        self.path = f"/api/improver/{round_id}"

    def request(
        self, action: str, data: dict | None = None, method: str = "POST"
    ) -> dict:
        path = f"{self.path}/{action}"
        try:
            response = self.client.request(method, path, json=data)
        except httpx.TransportError as exc:
            logger.warning("%s %s failed (%s).", method, path, type(exc).__name__)
            raise
        response.raise_for_status()
        return response.json()

    def status(self) -> dict:
        return self.request("status", method="GET")

    def progress(self, status: str, progress: int = 0) -> None:
        self.request("progress", {"status": status, "progress": progress}, "PUT")

    def allowed(self, action: str, data: dict) -> bool:
        try:
            try:
                self.request(action, data)
            except httpx.TransportError:
                self.request(action, data)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (409, 422):
                return False
            raise
        return True

"""Keep Copilot's OpenRouter connections independent of implicit proxy failures."""

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from urllib.request import getproxies, proxy_bypass

import httpx

logger = logging.getLogger(__name__)
TIMEOUT = httpx.Timeout(120, connect=8)
HOST = "openrouter.ai"
PROXY_VARIABLES = ("HTTPS_PROXY", "ALL_PROXY", "HTTP_PROXY")


class ConnectFailover(httpx.BaseTransport):
    def __init__(self, direct: httpx.BaseTransport, proxy: httpx.BaseTransport) -> None:
        self.direct = direct
        self.proxy = proxy

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        try:
            return self.direct.handle_request(request)
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            logger.info(
                "OpenRouter direct connection failed (%s). Trying the system proxy.",
                type(error).__name__,
            )
            return self.proxy.handle_request(request)

    def close(self) -> None:
        self.direct.close()
        self.proxy.close()


@cache
def client() -> httpx.Client:
    if any(os.getenv(key) or os.getenv(key.lower()) for key in PROXY_VARIABLES):
        return httpx.Client(timeout=TIMEOUT)
    # An explicit transport keeps HTTPX from automatically picking the OS proxy.
    direct = httpx.HTTPTransport()
    proxy = None if proxy_bypass(HOST) else getproxies().get("https")
    if not proxy:
        return httpx.Client(timeout=TIMEOUT, transport=direct)
    proxy_url = proxy if "://" in proxy else f"http://{proxy}"
    transport = ConnectFailover(direct, httpx.HTTPTransport(proxy=proxy_url))
    return httpx.Client(timeout=TIMEOUT, transport=transport)


@contextmanager
def connections() -> Iterator[None]:
    try:
        with client():
            yield
    finally:
        client.cache_clear()

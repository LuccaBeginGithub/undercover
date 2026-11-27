"""Transport helpers for the private MCP services."""

import os
from secrets import compare_digest

from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request

CONTEXT_URL = "http://127.0.0.1:8006/mcp"


def bearer_matches(request: Request, key: str) -> bool:
    supplied = request.headers.getlist("authorization")
    return bool(
        key
        and len(supplied) == 1
        and compare_digest(supplied[0].encode(), f"Bearer {key}".encode())
    )


def transport_security(service: str) -> TransportSecuritySettings:
    defaults = f"127.0.0.1:*,localhost:*,{service}:*"
    hosts = os.getenv(f"UNDERCOVER_{service.upper()}_HOSTS", defaults)
    return TransportSecuritySettings(
        allowed_hosts=[host.strip() for host in hosts.split(",") if host.strip()],
    )

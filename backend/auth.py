"""Resolve a verified Supabase session to an UnderCover handler."""

import os
import time
from functools import cache
from typing import Annotated

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from backend import store
from undercover_core.service_auth import AGENT_KEY_HEADER, require_agent

router = APIRouter(prefix="/api")
bearer = HTTPBearer(auto_error=False)
ISSUED_AT_SKEW_SECONDS = 5


class Handler(BaseModel):
    handler_id: str
    name: str
    email: str
    can_approve_over_limit: bool


class SigningKeys(jwt.PyJWKClient):
    def fetch_data(self):
        transport = httpx.HTTPTransport(retries=2)
        try:
            with httpx.Client(transport=transport, timeout=self.timeout) as client:
                response = client.get(self.uri)
                response.raise_for_status()
                return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise jwt.PyJWKClientConnectionError(
                "Cannot fetch Supabase signing keys."
            ) from exc


@cache
def signing_keys():
    url = os.getenv("VITE_SUPABASE_URL", "").rstrip("/")
    if not url:
        raise HTTPException(503, "Handler sign-in is not configured.")
    issuer = f"{url}/auth/v1"
    return issuer, SigningKeys(f"{issuer}/.well-known/jwks.json", timeout=8)


def current_handler(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Handler:
    if AGENT_KEY_HEADER in request.headers:
        raise HTTPException(401, "Use a handler session for this operation.")
    if credentials is None:
        raise HTTPException(401, "Sign in with a handler account.")
    issuer, keys = signing_keys()
    try:
        token = credentials.credentials
        claims = jwt.decode(
            token,
            keys.get_signing_key_from_jwt(token),
            algorithms=["ES256", "RS256"],
            audience="authenticated",
            issuer=issuer,
            options={"require": ["exp", "sub", "email", "iat"], "verify_iat": False},
        )
        issued = claims["iat"]
        if not isinstance(issued, int) or issued > time.time() + ISSUED_AT_SKEW_SECONDS:
            msg = "The token was issued in the future."
            raise jwt.ImmatureSignatureError(msg)
    except jwt.PyJWKClientConnectionError as exc:
        raise HTTPException(503, "Cannot reach handler sign-in. Try again.") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            401, "Your session expired or is invalid. Sign in again."
        ) from exc
    with store.database() as db:
        handlers = store.setting(db, "handlers")
    for record in handlers:
        if record.get("email", "").casefold() == str(claims["email"]).casefold():
            return Handler.model_validate(record)
    raise HTTPException(403, "This account is not an UnderCover handler.")


SignedIn = Annotated[Handler, Depends(current_handler)]


def handler_or_agent(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    if AGENT_KEY_HEADER in request.headers:
        require_agent(request)
    else:
        current_handler(request, credentials)


def senior_handler(handler: SignedIn) -> Handler:
    if not handler.can_approve_over_limit:
        raise HTTPException(403, "This action requires a senior claims handler.")
    return handler


Senior = Annotated[Handler, Depends(senior_handler)]


@router.get("/session", operation_id="read_handler_session")
def session(handler: SignedIn) -> Handler:
    """Identify the handler signed in to the dashboard."""
    return handler

"""Local Supabase Auth stand-in for the browser suite."""

import json
import time

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

ISSUER = "http://127.0.0.1:8012/auth/v1"
KEY = ec.generate_private_key(ec.SECP256R1())
JWK = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(KEY.public_key()))
JWK["kid"] = "local"
app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5181"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


def token(email: str, expires: int = 3600, issued_offset: int = 0) -> str:
    return jwt.encode(
        dict(iss=ISSUER, sub=email, email=email, aud="authenticated",
             exp=int(time.time()) + expires, iat=int(time.time()) + issued_offset),
        KEY,
        algorithm="ES256",
        headers={"kid": "local"},
    )


@app.get("/auth/v1/.well-known/jwks.json")
def jwks():
    return {"keys": [JWK]}


class Credentials(BaseModel):
    email: str
    password: str


@app.post("/auth/v1/token")
def login(credentials: Credentials):
    if credentials.password != "test-password":
        raise HTTPException(400, "Invalid credentials.")
    return dict(
        access_token=token(credentials.email),
        refresh_token="test-refresh",
        expires_in=3600,
        token_type="bearer",
        user=dict(id=credentials.email, email=credentials.email, aud="authenticated",
                  app_metadata={}, user_metadata={}),
    )


@app.post("/auth/v1/logout", status_code=204)
def logout():
    pass


@app.post("/api/v1/chat/completions")
def chat_completion(request: dict):
    assessment = {
        "grade_probabilities": {"F": 0.05, "C": 0.5, "B": 0.05, "A": 0.4},
        "same_grounds": 0.7,
        "same_section": 0.3,
    }
    return {
        "model": request["model"],
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(assessment)}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 1, "cost": 0.00001},
    }

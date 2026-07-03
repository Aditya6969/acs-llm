"""Verifies Clerk-issued session JWTs and resolves them to a local User row.

The frontend attaches the Clerk session token as `Authorization: Bearer <token>`.
We never call Clerk's backend API here -- verification is a pure JWT signature
check against Clerk's public JWKS, so there's no per-request network dependency
on Clerk beyond the (cached) JWKS fetch.
"""
from __future__ import annotations

import os

import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from api.db import get_db
from api.models import User

load_dotenv()

CLERK_ISSUER = os.environ.get("CLERK_ISSUER", "").rstrip("/")
_JWKS_CLIENT: jwt.PyJWKClient | None = None


def _jwks_client() -> jwt.PyJWKClient:
    global _JWKS_CLIENT
    if _JWKS_CLIENT is None:
        if not CLERK_ISSUER:
            raise RuntimeError("CLERK_ISSUER is not set -- required to verify Clerk session tokens.")
        _JWKS_CLIENT = jwt.PyJWKClient(f"{CLERK_ISSUER}/.well-known/jwks.json")
    return _JWKS_CLIENT


def _verify_token(token: str) -> dict:
    try:
        signing_key = _jwks_client().get_signing_key_from_jwt(token)
        return jwt.decode(token, signing_key.key, algorithms=["RS256"], issuer=CLERK_ISSUER)
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail=f"Invalid session token: {exc}") from None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")

    claims = _verify_token(auth_header.removeprefix("Bearer ").strip())
    clerk_user_id = claims.get("sub")
    if not clerk_user_id:
        raise HTTPException(status_code=401, detail="Token missing 'sub' claim")

    user = db.query(User).filter(User.clerk_user_id == clerk_user_id).first()
    if user is None:
        email = claims.get("email") or claims.get("email_address") or ""
        user = User(clerk_user_id=clerk_user_id, email=email)
        db.add(user)
        db.commit()
        db.refresh(user)
    return user

"""Bearer-token authentication and role dependencies for the API."""

from __future__ import annotations

import logging
import secrets
from typing import Callable

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPBearer

logger = logging.getLogger("praxisguard.auth")
_bearer = HTTPBearer(auto_error=False)
ROLE_ORDER = {"viewer": 1, "operator": 2, "approver": 3}


def _disabled() -> bool:
    if settings.PRAXIS_AUTH_DISABLED:
        return True
    return False


def _signer() -> TimestampSigner:
    return TimestampSigner(key=settings.PRAXIS_AUTH_SECRET, salt="praxisguard-auth")


def _auth_error(message: str = "Authentication required") -> HTTPException:
    return HTTPException(status_code=401, detail=message, headers={"WWW-Authenticate": "Bearer"})


def issue_token(user) -> str:
    return _signer().sign_object({"user_id": user.pk, "username": user.get_username()})


def authenticate_token(token: str):
    try:
        payload = _signer().unsign_object(token, max_age=settings.PRAXIS_AUTH_TOKEN_TTL_SECONDS)
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        raise _auth_error("Invalid or expired token")
    user = get_user_model().objects.filter(
        pk=payload.get("user_id"), is_active=True, username=payload.get("username")
    ).first()
    if user is None:
        raise _auth_error("Invalid or expired token")
    return user


def current_user(credentials=Depends(_bearer)):
    if _disabled():
        return None
    if credentials is None:
        raise _auth_error()
    return authenticate_token(credentials.credentials)


def require_role(role: str) -> Callable:
    if role not in ROLE_ORDER:
        raise ValueError(f"Unknown role {role}")

    def dependency(user=Depends(current_user)):
        if _disabled():
            return user
        if not user.groups.filter(name__in=[
            name for name, level in ROLE_ORDER.items() if level >= ROLE_ORDER[role]
        ]).exists():
            raise HTTPException(status_code=403, detail=f"{role} role required")
        return user

    return dependency


def require_ingest_key(x_ingest_key: str | None = Header(default=None, alias="X-Ingest-Key")):
    if not settings.PRAXIS_INGEST_KEY or not x_ingest_key or not secrets.compare_digest(
        x_ingest_key, settings.PRAXIS_INGEST_KEY
    ):
        raise _auth_error("Valid X-Ingest-Key required")
    return True


def role_name(user) -> str:
    if user is None:
        return "disabled"
    groups = {group.name for group in user.groups.all()}
    for role in ("approver", "operator", "viewer"):
        if role in groups:
            return role
    return "none"


def login_user(username: str, password: str):
    user = authenticate(username=username, password=password)
    if user is None or not user.is_active:
        raise _auth_error("Invalid username or password")
    return user

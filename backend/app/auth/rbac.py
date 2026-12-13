"""HMAC-SHA256 signed Bearer session tokens and dual-layer RBAC enforcement."""

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import time
from typing import Callable
import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db.models import User
from backend.app.db.session import get_db

_bearer_scheme = HTTPBearer(auto_error=False)
_REVOKED_JTIS: set[str] = set()

VALID_ROLES = {"requester", "product_manager", "engineer", "admin"}

ROLE_CAPABILITIES: dict[str, set[str]] = {
    "requester": {
        "case:create",
        "case:read_own",
        "message:post",
        "feedback:flag",
        "delivery:validate",
    },
    "product_manager": {
        "case:create",
        "case:read_all",
        "case:update_status",
        "message:post",
        "prd:approve",
        "conflict:resolve",
        "ticket:create",
        "ticket:update",
        "knowledge:manage",
        "feedback:flag",
    },
    "engineer": {
        "case:create",
        "case:read_all",
        "case:update_status",
        "message:post",
        "pr:approve",
        "ticket:create",
        "ticket:update",
        "knowledge:manage",
        "evals:run",
        "feedback:flag",
    },
    "admin": {
        "case:create",
        "case:read_all",
        "case:update_status",
        "message:post",
        "prd:approve",
        "conflict:resolve",
        "pr:approve",
        "ticket:create",
        "ticket:update",
        "knowledge:manage",
        "config:adjust_non_mandatory",
        "evals:run",
        "feedback:flag",
    },
}


@dataclass(frozen=True)
class AuthenticatedSession:
    """Verified user + token claims extracted from signed Bearer session token."""

    user: User
    jti: str
    exp: int


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _sign(data: bytes) -> str:
    sig = hmac.new(
        settings.resolveai_secret_key.encode("utf-8"),
        data,
        hashlib.sha256,
    ).digest()
    return _b64url_encode(sig)


def create_session_token(user: User, ttl_seconds: int = 86400) -> tuple[str, dict]:
    """Create an HMAC-SHA256 signed session token for an authenticated user."""
    now = int(time.time())
    payload = {
        "sub": user.id,
        "role": user.role,
        "email": user.email,
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + ttl_seconds,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig_b64 = _sign(payload_b64.encode("ascii"))
    return f"{payload_b64}.{sig_b64}", payload


def verify_session_token(token: str) -> dict:
    """Validate signature, expiry, and revocation status of a signed token."""
    if not token or "." not in token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session token format.",
        )

    parts = token.split(".")
    if len(parts) != 2:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed session token.",
        )

    payload_b64, sig_b64 = parts
    expected_sig = _sign(payload_b64.encode("ascii"))
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session token signature.",
        )

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Corrupted session token payload.",
        ) from exc

    now = int(time.time())
    if int(payload.get("exp", 0)) <= now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session token expired.",
        )

    jti = payload.get("jti")
    if not jti or jti in _REVOKED_JTIS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session token has been revoked.",
        )

    return payload


def revoke_session_token(jti: str) -> None:
    """Revoke a session token by its JTI."""
    _REVOKED_JTIS.add(jti)


def clear_revoked_tokens_for_tests() -> None:
    """Helper for isolated test cleanup."""
    _REVOKED_JTIS.clear()


def get_current_session(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthenticatedSession:
    """Authenticate request strictly via signed Bearer token (never X-User-Id)."""
    # Explicitly ignore X-User-Id even if present; require valid Bearer token
    _ = request.headers.get("X-User-Id")
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Bearer authentication token.",
        )

    payload = verify_session_token(creds.credentials)
    user = db.get(User, payload.get("sub"))
    if not user or user.role != payload.get("role"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user no longer valid.",
        )

    return AuthenticatedSession(user=user, jti=payload["jti"], exp=int(payload["exp"]))


def get_current_user(session: AuthenticatedSession = Depends(get_current_session)) -> User:
    """Return authenticated User model."""
    return session.user


def require_roles(*allowed_roles: str) -> Callable[[User], User]:
    """Dependency enforcing role-based access control at API endpoints."""

    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role}' is not authorized for this action.",
            )
        return current_user

    return _checker


def has_capability(role: str, capability: str) -> bool:
    """Check whether an RBAC role possesses a specific capability."""
    return capability in ROLE_CAPABILITIES.get(role, set())

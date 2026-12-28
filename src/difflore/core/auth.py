"""Authentication, signed bearer tokens, and workspace RBAC helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.api.deps import get_app_settings, get_db_session
from difflore.core.config import Settings
from difflore.core.errors import AuthenticationError, AuthorizationError
from difflore.db.models import User, WorkspaceMembership

WORKSPACE_ROLES = ("viewer", "member", "admin", "owner")
_ROLE_RANK = {role: idx for idx, role in enumerate(WORKSPACE_ROLES)}


@dataclass(frozen=True)
class Principal:
    """Authenticated user identity attached to an API request."""

    user_id: uuid.UUID
    external_id: str
    username: str
    is_authenticated: bool = True


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_access_token(
    *,
    user_id: uuid.UUID,
    external_id: str,
    username: str,
    secret_key: str,
    ttl_seconds: int = 86400,
) -> str:
    """Create an HMAC-SHA256 signed bearer token for a Difflore user."""
    now = int(time.time())
    header = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode()
    )
    payload = _b64url_encode(
        json.dumps(
            {
                "sub": str(user_id),
                "external_id": external_id,
                "username": username,
                "iat": now,
                "exp": now + ttl_seconds,
            },
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def verify_access_token(token: str, *, secret_key: str) -> Principal:
    """Verify an HMAC-SHA256 signed bearer token and return a Principal."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise AuthenticationError("Invalid bearer token format")

    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise AuthenticationError("Invalid bearer token signature")
        claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except AuthenticationError:
        raise
    except Exception as exc:
        raise AuthenticationError("Malformed bearer token") from exc

    exp = int(claims.get("exp", 0))
    if exp < int(time.time()):
        raise AuthenticationError("Bearer token has expired")

    try:
        user_id = uuid.UUID(str(claims["sub"]))
    except Exception as exc:
        raise AuthenticationError("Invalid subject in bearer token") from exc

    return Principal(
        user_id=user_id,
        external_id=str(claims.get("external_id", "")),
        username=str(claims.get("username", "unknown")),
        is_authenticated=True,
    )


def extract_bearer_token(request: Request) -> str | None:
    """Extract Bearer token from Authorization header if present."""
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return None
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationError("Authorization header must use Bearer scheme")
    return token.strip()


def get_optional_principal(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db_session),
) -> Principal | None:
    """Resolve authenticated Principal if token is provided; enforce when auth_enabled=True."""
    token = extract_bearer_token(request)
    if token is None:
        if settings.auth_enabled:
            raise AuthenticationError("Authentication required")
        return None

    principal = verify_access_token(
        token,
        secret_key=settings.auth_secret_key.get_secret_value(),
    )
    user = db.get(User, principal.user_id)
    if user is None:
        raise AuthenticationError("Authenticated user does not exist")
    request.state.principal = principal
    return principal


def require_authenticated_principal(
    principal: Principal | None = Depends(get_optional_principal),
) -> Principal:
    """Require an authenticated Principal even when global auth_enabled is False."""
    if principal is None:
        raise AuthenticationError("Authentication required")
    return principal


def require_workspace_role(
    db: Session,
    workspace_id: uuid.UUID,
    principal: Principal | None,
    *,
    min_role: str = "viewer",
    auth_required: bool = False,
) -> WorkspaceMembership | None:
    """Verify workspace membership and minimum role; raises 403 on cross-tenant access."""
    if principal is None:
        if auth_required:
            raise AuthenticationError("Authentication required")
        return None

    membership = db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == principal.user_id,
        )
    )
    if membership is None:
        raise AuthorizationError(
            "User is not a member of this workspace",
            details={"workspace_id": str(workspace_id), "user_id": str(principal.user_id)},
        )

    required_rank = _ROLE_RANK.get(min_role, 0)
    actual_rank = _ROLE_RANK.get(membership.role, -1)
    if actual_rank < required_rank:
        raise AuthorizationError(
            "Insufficient workspace role",
            details={"required_role": min_role, "actual_role": membership.role},
        )
    return membership


def get_user_workspace_ids(db: Session, user_id: uuid.UUID) -> list[uuid.UUID]:
    """Return all workspace IDs the given user is a member of."""
    return list(
        db.scalars(
            select(WorkspaceMembership.workspace_id).where(
                WorkspaceMembership.user_id == user_id
            )
        ).all()
    )

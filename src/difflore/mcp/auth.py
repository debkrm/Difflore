"""Authentication, workspace scoping, and authorization for MCP requests."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.core.config import Settings
from difflore.core.errors import AuthorizationError, ValidationError
from difflore.db.models import ActionClass, Repository, User, Workspace, WorkspaceMembership

DEFAULT_MCP_WORKSPACE_SLUG = "default"


@dataclass(frozen=True)
class McpPrincipal:
    """Authenticated MCP caller bound to a workspace and permission scopes."""

    token_id: str
    workspace_id: uuid.UUID
    user_id: uuid.UUID | None = None
    role: str = "reader"
    scopes: frozenset[str] = field(default_factory=lambda: frozenset({"read"}))
    subject: str = "mcp-client"


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()[:16]


def _default_scopes_for_role(role: str) -> frozenset[str]:
    normalized = role.strip().lower()
    if normalized in {"admin", "owner"}:
        return frozenset({"read", "write", "external", "admin"})
    if normalized in {"writer", "developer", "editor", "maintainer"}:
        return frozenset({"read", "write", "external"})
    return frozenset({"read"})


def parse_configured_tokens(settings: Settings) -> dict[str, dict[str, Any]]:
    """Parse `MCP_AUTH_TOKENS` into a map keyed by raw token.

    Supported formats:
    - JSON list of objects with keys `token`, `workspace_id`, `user_id`, `role`, `scopes`
    - JSON object mapping token -> config dict or role string
    - Comma-separated `token` or `token:workspace_uuid[:role]` entries
    """
    if settings.mcp_auth_tokens is None:
        return {}
    raw = settings.mcp_auth_tokens.get_secret_value().strip()
    if not raw:
        return {}

    parsed: dict[str, dict[str, Any]] = {}
    if raw.startswith("["):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AuthorizationError("Invalid JSON in MCP_AUTH_TOKENS configuration.") from exc
        if not isinstance(data, list):
            raise AuthorizationError("MCP_AUTH_TOKENS JSON array must be a list of objects.")
        for item in data:
            if not isinstance(item, dict) or not item.get("token"):
                continue
            token = str(item["token"]).strip()
            parsed[token] = dict(item)
        return parsed

    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AuthorizationError("Invalid JSON in MCP_AUTH_TOKENS configuration.") from exc
        if not isinstance(data, dict):
            raise AuthorizationError("MCP_AUTH_TOKENS JSON object must be a mapping.")
        for token, val in data.items():
            if isinstance(val, str):
                parsed[str(token).strip()] = {"role": val}
            elif isinstance(val, dict):
                parsed[str(token).strip()] = dict(val)
        return parsed

    for entry in raw.split(","):
        part = entry.strip()
        if not part:
            continue
        pieces = part.split(":")
        token = pieces[0].strip()
        cfg: dict[str, Any] = {}
        if len(pieces) >= 2 and pieces[1].strip():
            cfg["workspace_id"] = pieces[1].strip()
        if len(pieces) >= 3 and pieces[2].strip():
            cfg["role"] = pieces[2].strip()
        parsed[token] = cfg
    return parsed


class McpAuthenticator:
    """Authenticates Bearer tokens and resolves workspace-scoped `McpPrincipal`."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._config_error: str | None = None
        try:
            self._tokens = parse_configured_tokens(settings)
        except AuthorizationError as exc:
            self._tokens = {}
            self._config_error = exc.message

    def authenticate(
        self,
        bearer_token: str | None,
        *,
        db: Session | None = None,
    ) -> McpPrincipal:
        """Validate Bearer token and return a workspace-scoped `McpPrincipal`.

        Fail-closed: missing or unknown tokens are always rejected.
        """
        if self._config_error is not None:
            raise AuthorizationError(self._config_error)
        if not self._tokens:
            raise AuthorizationError(
                "MCP authentication is not configured (MCP_AUTH_TOKENS is empty)."
            )
        candidate = (bearer_token or "").strip()
        if candidate.lower().startswith("bearer "):
            candidate = candidate[7:].strip()
        if not candidate:
            raise AuthorizationError("Missing MCP Bearer token.")

        matched_cfg: dict[str, Any] | None = None
        for expected_token, cfg in self._tokens.items():
            if hmac.compare_digest(candidate, expected_token):
                matched_cfg = cfg
                break

        if matched_cfg is None:
            raise AuthorizationError("Invalid MCP Bearer token.")

        role = str(matched_cfg.get("role") or "reader").strip().lower()
        raw_scopes = matched_cfg.get("scopes")
        if isinstance(raw_scopes, (list, tuple, set)):
            scopes = frozenset(str(s).strip().lower() for s in raw_scopes if str(s).strip())
        else:
            scopes = _default_scopes_for_role(role)

        user_id: uuid.UUID | None = None
        if matched_cfg.get("user_id"):
            try:
                user_id = uuid.UUID(str(matched_cfg["user_id"]))
            except ValueError as exc:
                raise AuthorizationError("Invalid MCP token user_id configuration.") from exc

        workspace_id = self._resolve_workspace_id(matched_cfg.get("workspace_id"), user_id, db)
        subject = str(matched_cfg.get("subject") or f"mcp:{_hash_token(candidate)}")

        return McpPrincipal(
            token_id=_hash_token(candidate),
            workspace_id=workspace_id,
            user_id=user_id,
            role=role,
            scopes=scopes,
            subject=subject,
        )

    @staticmethod
    def _resolve_workspace_id(
        configured_workspace_id: Any,
        user_id: uuid.UUID | None,
        db: Session | None,
    ) -> uuid.UUID:
        if configured_workspace_id:
            try:
                ws_id = uuid.UUID(str(configured_workspace_id))
            except ValueError as exc:
                raise AuthorizationError("Invalid MCP token workspace_id configuration.") from exc
            if db is not None and user_id is not None:
                membership = db.execute(
                    select(WorkspaceMembership).where(
                        WorkspaceMembership.workspace_id == ws_id,
                        WorkspaceMembership.user_id == user_id,
                    )
                ).scalar_one_or_none()
                ws = db.get(Workspace, ws_id)
                user = db.get(User, user_id)
                is_owner = ws is not None and ws.owner_user_id == user_id
                if user is not None and membership is None and not is_owner:
                    raise AuthorizationError(
                        "Authenticated user is not a member of the configured workspace."
                    )
            return ws_id

        if db is not None:
            ws = db.execute(
                select(Workspace).where(Workspace.slug == DEFAULT_MCP_WORKSPACE_SLUG)
            ).scalar_one_or_none()
            if ws is None:
                ws = db.execute(select(Workspace)).scalars().first()
            if ws is not None:
                return ws.id

        return uuid.uuid5(uuid.NAMESPACE_DNS, "difflore-default-workspace")


def authorize_mcp_tool_call(
    principal: McpPrincipal,
    *,
    action_class: ActionClass,
    tool_name: str,
) -> None:
    """Enforce scope authorization for an MCP tool call."""
    if action_class == ActionClass.READ_ONLY:
        if "read" not in principal.scopes and "admin" not in principal.scopes:
            raise AuthorizationError(
                f"Principal '{principal.subject}' lacks 'read' scope for tool '{tool_name}'."
            )
        return

    if action_class == ActionClass.MUTATING:
        if "write" not in principal.scopes and "admin" not in principal.scopes:
            raise AuthorizationError(
                f"Principal '{principal.subject}' lacks 'write' scope for '{tool_name}'."
            )
        return

    if action_class == ActionClass.EXTERNAL_SIDE_EFFECT:
        if (
            "external" not in principal.scopes
            and "write" not in principal.scopes
            and "admin" not in principal.scopes
        ):
            raise AuthorizationError(
                f"Principal '{principal.subject}' lacks 'external' scope for tool '{tool_name}'."
            )


def resolve_scoped_repository(
    db: Session,
    principal: McpPrincipal,
    repo_full_name: str,
) -> Repository:
    """Resolve `repo_full_name` and enforce that it belongs to `principal.workspace_id`."""
    cleaned = repo_full_name.strip()
    if not cleaned or "/" not in cleaned:
        raise ValidationError(
            "repository must be in 'owner/name' format",
            details={"repository": repo_full_name},
        )
    repo = db.execute(
        select(Repository).where(Repository.full_name == cleaned)
    ).scalar_one_or_none()
    if repo is None:
        raise ValidationError(
            f"Repository '{cleaned}' is not registered in Difflore.",
            details={"repository": cleaned},
        )
    if repo.workspace_id != principal.workspace_id:
        raise AuthorizationError(
            f"Repository '{cleaned}' does not belong to workspace '{principal.workspace_id}'."
        )
    return repo

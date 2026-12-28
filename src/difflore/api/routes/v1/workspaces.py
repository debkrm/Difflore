"""Version 1 authentication, token issuance, and workspace membership management."""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Header, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.api.deps import get_app_settings, get_db_session
from difflore.core.auth import (
    WORKSPACE_ROLES,
    Principal,
    create_access_token,
    get_optional_principal,
    require_authenticated_principal,
    require_workspace_role,
)
from difflore.core.config import Settings
from difflore.core.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from difflore.core.observability import record_audit_event
from difflore.db.models import ActionClass, User, Workspace, WorkspaceMembership

router = APIRouter(tags=["auth", "workspaces"])


class TokenIssueRequest(BaseModel):
    external_id: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    display_name: str | None = Field(default=None, max_length=256)


class TokenIssueResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: uuid.UUID
    external_id: str
    username: str


class PrincipalResponse(BaseModel):
    user_id: uuid.UUID
    external_id: str
    username: str


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    slug: str = Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    owner_user_id: uuid.UUID | None = None


class WorkspaceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    owner_user_id: uuid.UUID
    created_at: datetime


class WorkspaceMemberUpsertRequest(BaseModel):
    user_id: uuid.UUID
    role: str = Field(default="member")


class WorkspaceMemberResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    created_at: datetime


@router.post("/auth/tokens", response_model=TokenIssueResponse)
def issue_access_token(
    body: TokenIssueRequest,
    x_auth_bootstrap_secret: str | None = Header(default=None),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> TokenIssueResponse:
    """Create or look up a user by external_id and issue a signed bearer token.

    Requires `X-Auth-Bootstrap-Secret` matching `AUTH_BOOTSTRAP_SECRET` when
    `auth_enabled=True` or `auth_bootstrap_secret` is configured.
    """
    expected_secret = (
        settings.auth_bootstrap_secret.get_secret_value()
        if settings.auth_bootstrap_secret is not None
        else None
    )
    if settings.auth_enabled or expected_secret is not None:
        if not expected_secret or not x_auth_bootstrap_secret:
            raise AuthenticationError("Bootstrap secret required to issue access tokens")
        if not hmac.compare_digest(x_auth_bootstrap_secret, expected_secret):
            raise AuthenticationError("Invalid bootstrap secret")

    user = db.scalar(select(User).where(User.external_id == body.external_id))
    if user is None:
        user = User(
            external_id=body.external_id,
            username=body.username,
            display_name=body.display_name,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

    token = create_access_token(
        user_id=user.id,
        external_id=user.external_id,
        username=user.username,
        secret_key=settings.auth_secret_key.get_secret_value(),
        ttl_seconds=settings.auth_token_ttl_seconds,
    )
    return TokenIssueResponse(
        access_token=token,
        expires_in=settings.auth_token_ttl_seconds,
        user_id=user.id,
        external_id=user.external_id,
        username=user.username,
    )


@router.get("/auth/me", response_model=PrincipalResponse)
def get_current_user(
    principal: Principal = Depends(require_authenticated_principal),
) -> PrincipalResponse:
    """Return the currently authenticated user principal."""
    return PrincipalResponse(
        user_id=principal.user_id,
        external_id=principal.external_id,
        username=principal.username,
    )


@router.post("/workspaces", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(
    body: WorkspaceCreateRequest,
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> WorkspaceResponse:
    """Create a workspace and assign the creator as owner."""
    existing = db.scalar(select(Workspace).where(Workspace.slug == body.slug))
    if existing is not None:
        raise ConflictError("Workspace slug already exists", details={"slug": body.slug})

    owner_id = principal.user_id if principal is not None else body.owner_user_id
    if owner_id is None:
        owner = db.scalar(select(User).where(User.external_id == "system:default"))
        if owner is None:
            owner = User(external_id="system:default", username="system", display_name="System")
            db.add(owner)
            db.flush()
        owner_id = owner.id
    elif db.get(User, owner_id) is None:
        raise NotFoundError("Owner user not found", details={"owner_user_id": str(owner_id)})

    ws = Workspace(name=body.name, slug=body.slug, owner_user_id=owner_id)
    db.add(ws)
    db.flush()

    membership = WorkspaceMembership(workspace_id=ws.id, user_id=owner_id, role="owner")
    db.add(membership)
    db.commit()
    db.refresh(ws)

    record_audit_event(
        db,
        tool_name="workspace_create",
        action_class=ActionClass.MUTATING.value,
        target_summary=f"Created workspace {ws.slug}",
        outcome="succeeded",
        workspace_id=ws.id,
        user_id=owner_id,
    )
    return WorkspaceResponse.model_validate(ws)


@router.get("/workspaces", response_model=list[WorkspaceResponse])
def list_workspaces(
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> list[WorkspaceResponse]:
    """List workspaces visible to the caller (all in dev mode, member-only when authenticated)."""
    if principal is not None:
        stmt = (
            select(Workspace)
            .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
            .where(WorkspaceMembership.user_id == principal.user_id)
            .order_by(Workspace.created_at.desc())
        )
    else:
        stmt = select(Workspace).order_by(Workspace.created_at.desc())
    return [WorkspaceResponse.model_validate(ws) for ws in db.scalars(stmt).all()]


@router.get("/workspaces/{workspace_id}/members", response_model=list[WorkspaceMemberResponse])
def list_workspace_members(
    workspace_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> list[WorkspaceMemberResponse]:
    """List members of a workspace."""
    if db.get(Workspace, workspace_id) is None:
        raise NotFoundError("Workspace not found", details={"workspace_id": str(workspace_id)})
    require_workspace_role(db, workspace_id, principal, min_role="viewer")
    members = list(
        db.scalars(
            select(WorkspaceMembership).where(WorkspaceMembership.workspace_id == workspace_id)
        ).all()
    )
    return [WorkspaceMemberResponse.model_validate(m) for m in members]


@router.post(
    "/workspaces/{workspace_id}/members",
    response_model=WorkspaceMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
def upsert_workspace_member(
    workspace_id: uuid.UUID,
    body: WorkspaceMemberUpsertRequest,
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> WorkspaceMemberResponse:
    """Add or update a user's role in a workspace."""
    if body.role not in WORKSPACE_ROLES:
        raise ValidationError(
            "Invalid workspace role",
            details={"role": body.role, "allowed": list(WORKSPACE_ROLES)},
        )
    if db.get(Workspace, workspace_id) is None:
        raise NotFoundError("Workspace not found", details={"workspace_id": str(workspace_id)})
    if db.get(User, body.user_id) is None:
        raise NotFoundError("User not found", details={"user_id": str(body.user_id)})
    require_workspace_role(db, workspace_id, principal, min_role="admin")

    existing = db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == body.user_id,
        )
    )
    if existing is not None:
        existing.role = body.role
        db.commit()
        db.refresh(existing)
        member = existing
    else:
        member = WorkspaceMembership(
            workspace_id=workspace_id,
            user_id=body.user_id,
            role=body.role,
        )
        db.add(member)
        db.commit()
        db.refresh(member)

    record_audit_event(
        db,
        tool_name="workspace_member_upsert",
        action_class=ActionClass.MUTATING.value,
        target_summary=f"Set user {body.user_id} role to {body.role}",
        outcome="succeeded",
        workspace_id=workspace_id,
        user_id=principal.user_id if principal else None,
    )
    return WorkspaceMemberResponse.model_validate(member)


@router.delete(
    "/workspaces/{workspace_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_workspace_member(
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> None:
    """Remove a member from a workspace."""
    require_workspace_role(db, workspace_id, principal, min_role="admin")
    membership = db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
        )
    )
    if membership is None:
        raise NotFoundError(
            "Workspace membership not found",
            details={"workspace_id": str(workspace_id), "user_id": str(user_id)},
        )
    db.delete(membership)
    db.commit()
    record_audit_event(
        db,
        tool_name="workspace_member_remove",
        action_class=ActionClass.MUTATING.value,
        target_summary=f"Removed user {user_id} from workspace {workspace_id}",
        outcome="succeeded",
        workspace_id=workspace_id,
        user_id=principal.user_id if principal else None,
    )

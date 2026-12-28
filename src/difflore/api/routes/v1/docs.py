"""Version 1 `/docs` grounded documentation proposal and PR delivery endpoints (M7)."""

from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from difflore.agent.llm import estimate_tokens
from difflore.api.deps import get_app_settings, get_db_session, get_docs_service, get_pr_service
from difflore.api.schemas import (
    ChunkCitationResponse,
    DocsProposeRequest,
    DocsProposeResponse,
    PrApproveRequest,
    PrApproveResponse,
    PrStatusResponse,
)
from difflore.core.auth import Principal, get_optional_principal, require_workspace_role
from difflore.core.config import Settings
from difflore.core.cost import active_llm_model, record_usage
from difflore.core.errors import NotFoundError
from difflore.core.logging import request_id_var
from difflore.db.models import ActionApproval
from difflore.docs.service import DocsProposeParams, DocsService
from difflore.pr.service import PrApproveParams, PrService

router = APIRouter(tags=["docs"])


def _ensure_docs_proposal(db: Session, proposal_id: uuid.UUID) -> None:
    record = db.get(ActionApproval, proposal_id)
    if record is not None and (record.action_bundle_json or {}).get("kind") != "docs":
        raise NotFoundError(
            "Docs proposal not found",
            details={"proposal_id": str(proposal_id)},
        )


@router.post("/docs/propose", response_model=DocsProposeResponse)
def propose_docs_change(
    body: DocsProposeRequest,
    request: Request,
    db: Session = Depends(get_db_session),
    docs_service: DocsService = Depends(get_docs_service),
    settings: Settings = Depends(get_app_settings),
    principal: Principal | None = Depends(get_optional_principal),
) -> DocsProposeResponse:
    """Discover API/code/test/doc state and propose a validated documentation PR."""
    if body.workspace_id is not None:
        require_workspace_role(db, body.workspace_id, principal, min_role="member")
    req_id = getattr(request.state, "request_id", None) or request_id_var.get()
    started = time.perf_counter()
    res = docs_service.propose_docs(
        db,
        DocsProposeParams(
            target=body.target,
            instructions=body.instructions,
            request_id=req_id,
            workspace_id=body.workspace_id,
            repository_id=body.repository_id,
            repository_full_name=body.repository,
            branch_name=body.branch,
            working_branch=body.working_branch,
            test_command=body.test_command,
            user_id=body.user_id or (principal.user_id if principal else None),
            user_external_id=body.user_external_id,
            conversation_id=body.conversation_id,
        ),
    )
    latency_ms = int((time.perf_counter() - started) * 1000)
    prompt_tokens = estimate_tokens(body.target) + estimate_tokens(body.instructions or "")
    completion_tokens = estimate_tokens(res.summary) + estimate_tokens(res.proposed_diff)
    record_usage(
        db,
        task_type="docs",
        provider=settings.llm_provider,
        model=active_llm_model(settings),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        tool_calls_count=len(res.citations),
        latency_ms=latency_ms,
        workspace_id=res.workspace_id,
        user_id=body.user_id or (principal.user_id if principal else None),
        repository_id=res.repository_id,
        request_id=req_id,
    )
    return DocsProposeResponse(
        proposal_id=res.proposal_id,
        approval_id=res.approval_id,
        request_id=res.request_id,
        workspace_id=res.workspace_id,
        repository_id=res.repository_id,
        repository=res.repository,
        base_branch=res.base_branch,
        working_branch=res.working_branch,
        status=res.status,
        target=res.target,
        summary=res.summary,
        proposed_diff=res.proposed_diff,
        touched_files=res.touched_files,
        diff_sha256=res.diff_sha256,
        validation_warnings=res.validation_warnings,
        discovery=res.discovery,
        citations=[
            ChunkCitationResponse(
                chunk_id=c.chunk_id,
                repository=c.repository,
                branch=c.branch,
                commit_sha=c.commit_sha,
                file_path=c.file_path,
                symbol_name=c.symbol_name,
                symbol_type=c.symbol_type,
                start_line=c.start_line,
                end_line=c.end_line,
                score=c.score,
            )
            for c in res.citations
        ],
        artifact_ref=res.artifact_ref,
        action_bundle=res.action_bundle,
        rollback_guidance=res.rollback_guidance,
    )


@router.post("/docs/{proposal_id}/approve", response_model=PrApproveResponse)
def approve_docs_change(
    proposal_id: uuid.UUID,
    body: PrApproveRequest,
    request: Request,
    db: Session = Depends(get_db_session),
    pr_service: PrService = Depends(get_pr_service),
) -> PrApproveResponse:
    """Approve or reject a `/docs` proposal, reusing the M6 isolated PR execution workflow."""
    _ensure_docs_proposal(db, proposal_id)
    req_id = getattr(request.state, "request_id", None) or request_id_var.get()
    res = pr_service.approve_and_execute(
        db,
        PrApproveParams(
            proposal_id=proposal_id,
            approved=body.approved,
            request_id=req_id,
            clone_url=body.clone_url,
            push_branch=body.push_branch,
            user_id=body.user_id,
            user_external_id=body.user_external_id,
        ),
    )
    return PrApproveResponse(
        proposal_id=res.proposal_id,
        approval_id=res.approval_id,
        request_id=res.request_id,
        workspace_id=res.workspace_id,
        repository_id=res.repository_id,
        repository=res.repository,
        base_branch=res.base_branch,
        working_branch=res.working_branch,
        status=res.status,
        commit_sha=res.commit_sha,
        pr_url=res.pr_url,
        pr_number=res.pr_number,
        test_before_passed=res.test_before_passed,
        test_after_passed=res.test_after_passed,
        artifact_refs=res.artifact_refs,
        rollback_guidance=res.rollback_guidance,
        error_message=res.error_message,
    )


@router.get("/docs/{proposal_id}", response_model=PrStatusResponse)
def get_docs_proposal_status(
    proposal_id: uuid.UUID,
    workspace_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    pr_service: PrService = Depends(get_pr_service),
) -> PrStatusResponse:
    """Retrieve the current status and artifacts of a workspace-scoped `/docs` proposal."""
    _ensure_docs_proposal(db, proposal_id)
    record = pr_service.get_proposal(db, proposal_id, workspace_id=workspace_id)
    return PrStatusResponse(
        proposal_id=record.id,
        status=record.status,
        repository_id=record.repository_id,
        base_branch=record.branch_name,
        working_branch=record.working_branch,
        task=record.task_description,
        touched_files=record.touched_files_json,
        action_bundle=record.action_bundle_json,
        result=record.result_json,
    )

"""Version 1 `/fix` proposal-mode diagnosis endpoint."""

from __future__ import annotations

import time
from dataclasses import asdict

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from difflore.agent.llm import estimate_tokens
from difflore.api.deps import get_app_settings, get_db_session, get_fix_service
from difflore.api.schemas import ChunkCitationResponse, FixRequest, FixResponse
from difflore.core.auth import Principal, get_optional_principal, require_workspace_role
from difflore.core.config import Settings
from difflore.core.cost import active_llm_model, record_usage
from difflore.core.logging import request_id_var
from difflore.fix.service import FixRequestParams, FixService

router = APIRouter(tags=["fix"])


@router.post("/fix", response_model=FixResponse)
def diagnose_bug_proposal(
    body: FixRequest,
    request: Request,
    db: Session = Depends(get_db_session),
    fix_service: FixService = Depends(get_fix_service),
    settings: Settings = Depends(get_app_settings),
    principal: Principal | None = Depends(get_optional_principal),
) -> FixResponse:
    """Diagnose a failure and propose a statically validated unified diff without applying it."""
    if body.workspace_id is not None:
        require_workspace_role(db, body.workspace_id, principal, min_role="viewer")
    req_id = getattr(request.state, "request_id", None) or request_id_var.get()
    started = time.perf_counter()
    res = fix_service.diagnose(
        db,
        FixRequestParams(
            error_input=body.error_input,
            request_id=req_id,
            workspace_id=body.workspace_id,
            repository_id=body.repository_id,
            repository_full_name=body.repository,
            branch_name=body.branch,
            test_target=body.test_target,
            user_id=body.user_id or (principal.user_id if principal else None),
            user_external_id=body.user_external_id,
        ),
    )
    latency_ms = int((time.perf_counter() - started) * 1000)
    prompt_tokens = estimate_tokens(body.error_input) + len(res.citations) * 250
    completion_tokens = estimate_tokens(res.root_cause) + estimate_tokens(res.proposed_diff)
    record_usage(
        db,
        task_type="fix",
        provider=settings.llm_provider,
        model=active_llm_model(settings),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        tool_calls_count=len(res.citations),
        latency_ms=latency_ms,
        workspace_id=res.workspace_id,
        user_id=body.user_id or (principal.user_id if principal else None),
        repository_id=res.repository_id,
        commit_sha=res.commit_sha,
        request_id=req_id,
    )
    return FixResponse(
        request_id=res.request_id,
        workspace_id=res.workspace_id,
        repository_id=res.repository_id,
        repository=res.repository,
        branch=res.branch,
        commit_sha=res.commit_sha,
        status=res.status,
        bug_category=res.bug_category,
        bug_category_label=res.bug_category_label,
        classifier_confidence=res.classifier_confidence,
        evidence_signals=res.evidence_signals,
        root_cause=res.root_cause,
        diagnosis_confidence=res.diagnosis_confidence,
        citations=[ChunkCitationResponse(**asdict(c)) for c in res.citations],
        proposed_diff=res.proposed_diff,
        patch_valid=res.patch_valid,
        patch_validation_errors=res.patch_validation_errors,
        touched_files=res.touched_files,
        diff_sha256=res.diff_sha256,
        artifact_ref=res.artifact_ref,
        selected_tests=res.selected_tests,
        test_plan=res.test_plan,
        missing_evidence=res.missing_evidence,
    )

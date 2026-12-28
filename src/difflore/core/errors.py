"""Domain exceptions and FastAPI error handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from difflore.core.logging import request_id_var


class DiffloreError(Exception):
    """Base application exception mapped to a structured HTTP JSON error."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code
        self.details = details or {}


class NotFoundError(DiffloreError):
    status_code = 404
    error_code = "not_found"


class ConflictError(DiffloreError):
    status_code = 409
    error_code = "conflict"


class AuthorizationError(DiffloreError):
    status_code = 403
    error_code = "forbidden"


class AuthenticationError(DiffloreError):
    status_code = 401
    error_code = "unauthorized"


class ValidationError(DiffloreError):
    status_code = 422
    error_code = "validation_error"


class RateLimitError(DiffloreError):
    status_code = 429
    error_code = "rate_limit_exceeded"


class ServiceUnavailableError(DiffloreError):
    status_code = 503
    error_code = "service_unavailable"


def _error_payload(
    *,
    code: str,
    message: str,
    details: Any = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details if details is not None else {},
        },
        "request_id": request_id or request_id_var.get(),
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Attach consistent structured error handlers to the FastAPI app."""

    @app.exception_handler(DiffloreError)
    async def handle_difflore_error(request: Request, exc: DiffloreError) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None) or request_id_var.get()
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(
                code=exc.error_code,
                message=exc.message,
                details=exc.details,
                request_id=req_id,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None) or request_id_var.get()
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                code="request_validation_error",
                message="Request validation failed",
                details={"errors": exc.errors()},
                request_id=req_id,
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None) or request_id_var.get()
        return JSONResponse(
            status_code=500,
            content=_error_payload(
                code="internal_server_error",
                message="An unexpected internal error occurred",
                details={},
                request_id=req_id,
            ),
        )

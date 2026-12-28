"""FastAPI HTTP JSON-RPC endpoint for the Difflore MCP server."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse

from difflore.api.deps import get_mcp_server
from difflore.mcp.server import DiffloreMcpServer

router = APIRouter(tags=["mcp"])


@router.post("/mcp")
def mcp_endpoint(
    payload: dict[str, Any],
    authorization: str | None = Header(default=None),
    mcp_server: DiffloreMcpServer = Depends(get_mcp_server),
) -> Response:
    """Handle JSON-RPC 2.0 MCP requests over HTTP."""
    rpc_response = mcp_server.handle_request(payload, bearer_token=authorization)
    if rpc_response is None:
        return Response(status_code=204)

    body = rpc_response.model_dump(exclude_none=True)
    if rpc_response.error is not None:
        if rpc_response.error.code == -32001:
            return JSONResponse(status_code=401, content=body)
        if rpc_response.error.code == -32003:
            return JSONResponse(status_code=403, content=body)
    return JSONResponse(status_code=200, content=body)

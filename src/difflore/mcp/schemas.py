"""Stable JSON-RPC 2.0 and MCP protocol schemas for Difflore."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class JsonRpcError(BaseModel):
    """JSON-RPC 2.0 error payload."""

    code: int
    message: str
    data: dict[str, Any] | None = None


class JsonRpcRequest(BaseModel):
    """Incoming JSON-RPC 2.0 request or notification."""

    jsonrpc: Literal["2.0"] = "2.0"
    id: int | str | None = None
    method: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)


class JsonRpcResponse(BaseModel):
    """Outgoing JSON-RPC 2.0 response."""

    jsonrpc: Literal["2.0"] = "2.0"
    id: int | str | None = None
    result: dict[str, Any] | None = None
    error: JsonRpcError | None = None


class McpToolAnnotations(BaseModel):
    """MCP tool behavioral hints."""

    readOnlyHint: bool = True
    destructiveHint: bool = False
    idempotentHint: bool = True
    openWorldHint: bool = False


class McpToolSchema(BaseModel):
    """Stable MCP tool descriptor exposed via `tools/list`."""

    name: str
    description: str
    inputSchema: dict[str, Any]
    annotations: McpToolAnnotations = Field(default_factory=McpToolAnnotations)


class McpResource(BaseModel):
    """Concrete MCP resource descriptor exposed via `resources/list`."""

    uri: str
    name: str
    description: str
    mimeType: str = "application/json"


class McpResourceTemplate(BaseModel):
    """Parameterized MCP resource template exposed via `resources/templates/list`."""

    uriTemplate: str
    name: str
    description: str
    mimeType: str = "application/json"


class McpResourceContent(BaseModel):
    """Resource payload returned by `resources/read`."""

    uri: str
    mimeType: str = "application/json"
    text: str


class NormalizedToolError(BaseModel):
    """Normalized error envelope for native and external MCP tool failures."""

    code: str
    message: str
    provider: str = "difflore"
    retryable: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)

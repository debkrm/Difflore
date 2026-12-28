# Milestone 8 — MCP tool server and external MCP integrations

## Goal

Make Difflore's capabilities reusable by other AI clients and connect selected external systems.

## Work Items

- Expose approved Difflore tools through an MCP server.
- Define stable MCP tool schemas and resource representations.
- Add authentication, workspace scoping, and authorization to MCP requests.
- Expose useful resources such as repository summaries, indexed symbols, and recent task reports.
- Add GitHub as the only external MCP integration in the first production milestone. Defer Jira and Postgres connectors until the core workflow is stable.
- Normalize external tool errors and preserve provider-specific metadata.
- Test MCP interoperability with at least one external LLM client.

## Deliverables

- Difflore MCP server.
- MCP integration test suite.
- One working external MCP connection.
- Documentation for installing and authenticating the MCP server.

## Exit Criteria

- An external MCP-capable client can discover and safely call Difflore tools.
- Permissions and audit logs apply equally to native and MCP-triggered actions.

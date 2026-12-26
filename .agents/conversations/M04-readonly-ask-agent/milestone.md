# Milestone 4 — Read-only AI agent and `/ask`

**Goal:** Build a dependable agent for codebase questions before permitting mutations.

## Work Items

- Implement an agent orchestrator with explicit state:
  - user request
  - plan
  - tool calls
  - observations
  - retrieved context
  - final response
- Implement the read-only tools first:
  - `search_code`
  - `read_file`
  - `list_repository`
  - `get_git_history`
  - `search_web`
- Add tool schemas, input validation, timeouts, output size limits, and structured errors.
- Implement a bounded ReAct-style loop with maximum steps, token budget, and cancellation.
- Add conversation memory scoped to workspace, repository, and user.
- Distinguish trusted system instructions from untrusted repository content.
- Stream intermediate status and final responses over SSE.
- Add citations and confidence/uncertainty language to responses.

## Deliverables

- Working `/ask` flow through the chosen chat integration.
- Read-only agent with traceable tool execution.
- Streaming response endpoint.
- Conversation history and memory persistence.

## Exit Criteria

- Difflore can answer architecture and implementation questions with useful citations.
- The agent cannot modify files or execute arbitrary commands in this milestone.
- Runaway loops, oversized outputs, and tool failures are handled predictably.

"""Discord Gateway bot and /ask slash command handler."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx

from difflore.core.config import Settings, get_settings
from difflore.core.errors import ValidationError

logger = logging.getLogger(__name__)

DISCORD_API_BASE = "https://discord.com/api/v10"
DISCORD_GATEWAY_URL = "wss://gateway.discord.gg/?v=10&encoding=json"
DISCORD_MESSAGE_LIMIT = 2000


def build_ask_command_definition() -> dict[str, Any]:
    """Return Discord slash command schema for `/ask`."""
    return {
        "name": "ask",
        "description": "Ask a read-only question about an indexed repository.",
        "type": 1,
        "options": [
            {
                "name": "question",
                "description": "Question about architecture, symbols, data flow, or errors",
                "type": 3,
                "required": True,
            },
            {
                "name": "repository",
                "description": "Target repository (owner/name)",
                "type": 3,
                "required": False,
            },
            {
                "name": "branch",
                "description": "Target branch name",
                "type": 3,
                "required": False,
            },
            {
                "name": "path_filter",
                "description": "Optional directory or file path prefix",
                "type": 3,
                "required": False,
            },
        ],
    }


def build_fix_command_definition() -> dict[str, Any]:
    """Return Discord slash command schema for `/fix` (proposal mode)."""
    return {
        "name": "fix",
        "description": "Diagnose a failure and propose a reviewable patch (proposal-only).",
        "type": 1,
        "options": [
            {
                "name": "error_input",
                "description": "Stack trace, failing test output, or error log",
                "type": 3,
                "required": True,
            },
            {
                "name": "repository",
                "description": "Target repository (owner/name)",
                "type": 3,
                "required": False,
            },
            {
                "name": "branch",
                "description": "Target branch name",
                "type": 3,
                "required": False,
            },
            {
                "name": "test_target",
                "description": "Specific test file or test case to focus on",
                "type": 3,
                "required": False,
            },
        ],
    }


def build_docs_command_definition() -> dict[str, Any]:
    """Return Discord slash command schema for `/docs` (approval-gated)."""
    return {
        "name": "docs",
        "description": "Generate grounded documentation updates and open a PR after approval.",
        "type": 1,
        "options": [
            {
                "name": "target",
                "description": "Documentation scope (e.g., README, api-reference, or module path)",
                "type": 3,
                "required": True,
            },
            {
                "name": "instructions",
                "description": "Optional specific documentation instructions",
                "type": 3,
                "required": False,
            },
            {
                "name": "repository",
                "description": "Target repository (owner/name)",
                "type": 3,
                "required": False,
            },
            {
                "name": "branch",
                "description": "Target base branch name",
                "type": 3,
                "required": False,
            },
        ],
    }


def build_pr_command_definition() -> dict[str, Any]:
    """Return Discord slash command schema for `/pr` (approval-gated)."""
    return {
        "name": "pr",
        "description": "Propose a controlled code change and open a PR after explicit approval.",
        "type": 1,
        "options": [
            {
                "name": "task",
                "description": "Change task (e.g., add retry logic to HTTP client)",
                "type": 3,
                "required": True,
            },
            {
                "name": "repository",
                "description": "Target repository (owner/name)",
                "type": 3,
                "required": False,
            },
            {
                "name": "branch",
                "description": "Target base branch name",
                "type": 3,
                "required": False,
            },
            {
                "name": "test_command",
                "description": "Allowlisted test command (default: pytest -q)",
                "type": 3,
                "required": False,
            },
        ],
    }


def build_pr_approval_components(proposal_id: str) -> list[dict[str, Any]]:
    """Return Discord message action-row buttons for explicit `/pr` approval."""
    return [
        {
            "type": 1,
            "components": [
                {
                    "type": 2,
                    "style": 3,
                    "label": "Approve & Run Tests",
                    "custom_id": f"pr_approve:{proposal_id}",
                },
                {
                    "type": 2,
                    "style": 4,
                    "label": "Reject",
                    "custom_id": f"pr_reject:{proposal_id}",
                },
            ],
        }
    ]


def format_discord_docs_reply(payload: dict[str, Any]) -> str:
    """Format a `/api/v1/docs/propose` response within Discord's 2000-char limit."""
    repo = payload.get("repository", "")
    base_branch = payload.get("base_branch", "")
    working_branch = payload.get("working_branch", "")
    target = payload.get("target", "docs")
    status = payload.get("status", "awaiting_approval")
    proposal_id = payload.get("proposal_id", "")
    touched = payload.get("touched_files") or []
    summary = str(payload.get("summary") or "").strip()
    diff = str(payload.get("proposed_diff") or "").strip()
    citations = payload.get("citations") or []

    files_str = ", ".join(f"`{f}`" for f in touched[:5]) if touched else "`(none)`"
    cite_str = ", ".join(f"`{c.get('file_path', '')}`" for c in citations[:4])
    header = (
        f"**`{repo}` (`{working_branch}` -> `{base_branch}`) — `/docs` Confirmation Gate**\n"
        f"**Target:** `{target}` | **Status:** `{status}` | **Proposal ID:** `{proposal_id}`\n"
        f"**Files:** {files_str}\n"
    )
    if cite_str:
        header += f"**Citations:** {cite_str}\n"
    if summary:
        header += f"**Summary:** {summary[:220]}\n"
    header += "Click **Approve & Run Tests** or **Reject** below.\n"
    diff_block = f"\n```diff\n{diff[:900]}\n```" if diff else ""
    return f"{header}{diff_block}"[:DISCORD_MESSAGE_LIMIT]


def format_discord_pr_reply(payload: dict[str, Any]) -> str:
    """Format a `/api/v1/pr/propose` or `/approve` response within 2000 chars."""
    repo = payload.get("repository", "")
    base_branch = payload.get("base_branch", "")
    working_branch = payload.get("working_branch", "")
    status = payload.get("status", "awaiting_approval")
    proposal_id = payload.get("proposal_id", "")
    pr_url = payload.get("pr_url")
    test_before = payload.get("test_before_passed")
    test_after = payload.get("test_after_passed")
    err_msg = payload.get("error_message")
    diff = str(payload.get("proposed_diff") or "").strip()
    touched = payload.get("touched_files") or []
    bundle = payload.get("action_bundle") or {}
    test_cmd = bundle.get("test_command") or "pytest -q"

    if pr_url or status in {"pr_created", "rejected", "failed"}:
        lines = [
            f"**`{repo}` (`{working_branch}` -> `{base_branch}`) — `/pr` {status}**",
            f"Proposal ID: `{proposal_id}`",
        ]
        if test_before is not None or test_after is not None:
            lines.append(f"Tests: before=`{test_before}`, after=`{test_after}`")
        if pr_url:
            lines.append(f"PR: {pr_url}")
        if err_msg:
            lines.append(f"Error: {err_msg}")
        return "\n".join(lines)[:DISCORD_MESSAGE_LIMIT]

    files_str = ", ".join(f"`{f}`" for f in touched[:5]) if touched else "`(none)`"
    header = (
        f"**`{repo}` (`{working_branch}` -> `{base_branch}`) — `/pr` Confirmation Gate**\n"
        f"**Status:** `{status}` | **Proposal ID:** `{proposal_id}`\n"
        f"**Files:** {files_str}\n"
        f"**Test Command:** `{test_cmd}`\n"
        "Click **Approve & Run Tests** or **Reject** below.\n"
    )
    diff_block = f"\n```diff\n{diff[:1100]}\n```" if diff else ""
    return f"{header}{diff_block}"[:DISCORD_MESSAGE_LIMIT]


def _truncate_markdown_cleanly(text: str, limit: int) -> str:
    """Truncate text at a newline or word boundary and close any open code fence."""
    if len(text) <= limit:
        return text
    cutoff = max(0, limit - 12)
    slice_text = text[:cutoff]
    nl = slice_text.rfind("\n")
    sp = slice_text.rfind(" ")
    split_at = nl if nl > cutoff // 2 else (sp if sp > cutoff // 2 else cutoff)
    truncated = slice_text[:split_at].rstrip()
    if truncated.count("```") % 2 != 0:
        truncated += "\n```"
    return f"{truncated}\n..."


def format_discord_fix_reply(payload: dict[str, Any]) -> str:
    """Format an `/api/v1/fix` response within Discord's 2000-char message limit."""
    repo = payload.get("repository", "")
    branch = payload.get("branch", "")
    commit = str(payload.get("commit_sha") or "HEAD")[:8]
    cat_label = payload.get("bug_category_label", "unknown/needs investigation")
    clf_conf = payload.get("classifier_confidence", 0.0)
    root_cause = str(payload.get("root_cause") or "").strip()
    diff = str(payload.get("proposed_diff") or "").strip()
    test_plan = payload.get("test_plan") or []

    header = (
        f"**`{repo}@{commit}` (`{branch}`) — `/fix` Proposal**\n"
        f"**Category:** `{cat_label}` (confidence: `{clf_conf}`)\n"
    )
    plan_text = (
        "\n**Test Plan:**\n" + "\n".join(f"- {step}" for step in test_plan[:3]) if test_plan else ""
    )
    diff_block = f"\n```diff\n{diff[:700]}\n```" if diff else ""
    footer = f"{diff_block}{plan_text}"
    max_body = DISCORD_MESSAGE_LIMIT - len(header) - len(footer) - 20
    if len(root_cause) > max_body:
        root_cause = _truncate_markdown_cleanly(root_cause, max(50, max_body))
    return f"{header}{root_cause}{footer}"[:DISCORD_MESSAGE_LIMIT]


def format_discord_ask_reply(payload: dict[str, Any]) -> str:
    """Format an `/api/v1/ask` JSON response within Discord's 2000-char message limit."""
    answer = str(payload.get("answer") or "No answer generated.").strip()
    repo = payload.get("repository", "")
    branch = payload.get("branch", "")
    commit = str(payload.get("commit_sha") or "HEAD")[:8]
    confidence = payload.get("confidence", "low")
    citations = payload.get("citations") or []

    header = f"**`{repo}@{commit}` (`{branch}`)** | Confidence: `{confidence}`\n"
    cite_lines: list[str] = []
    for c in citations[:5]:
        fp = c.get("file_path", "")
        s = c.get("start_line", 1)
        e = c.get("end_line", s)
        cite_lines.append(f"- `[{repo}@{commit}:{fp}#L{s}-L{e}]`")

    footer = ("\n**Citations:**\n" + "\n".join(cite_lines)) if cite_lines else ""
    max_body = DISCORD_MESSAGE_LIMIT - len(header) - len(footer) - 20
    if len(answer) > max_body:
        answer = _truncate_markdown_cleanly(answer, max(50, max_body))
    return f"{header}{answer}{footer}"[:DISCORD_MESSAGE_LIMIT]


def extract_ask_options(interaction: dict[str, Any]) -> dict[str, str | None]:
    """Extract `/ask` options and Discord user/channel metadata from an interaction."""
    data = interaction.get("data") or {}
    options_map: dict[str, str] = {}
    for opt in data.get("options") or []:
        if isinstance(opt, dict) and "name" in opt and "value" in opt:
            options_map[str(opt["name"])] = str(opt["value"])

    member_user = (interaction.get("member") or {}).get("user") or {}
    direct_user = interaction.get("user") or {}
    user_obj = member_user or direct_user
    discord_user_id = str(user_obj.get("id") or "anonymous")
    return {
        "question": options_map.get("question", ""),
        "repository": options_map.get("repository"),
        "branch": options_map.get("branch"),
        "path_filter": options_map.get("path_filter"),
        "user_external_id": f"discord:{discord_user_id}",
        "channel_id": str(interaction.get("channel_id") or ""),
    }


class DiscordAskBot:
    """Lightweight Discord Gateway + REST handler for `/ask`."""

    def __init__(
        self,
        *,
        bot_token: str,
        application_id: str,
        api_base_url: str = "http://127.0.0.1:8000",
        discord_client: httpx.Client | None = None,
        api_client: httpx.Client | None = None,
    ) -> None:
        if not bot_token or not application_id:
            raise ValidationError("DISCORD_BOT_TOKEN and DISCORD_APPLICATION_ID are required")
        self._token = bot_token
        self._app_id = application_id
        self._api_base = api_base_url.rstrip("/")
        self._discord_client = discord_client
        self._api_client = api_client

    def _discord_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bot {self._token}", "Content-Type": "application/json"}

    def register_commands(self) -> dict[str, Any]:
        """Register `/ask`, `/fix`, and `/pr` global slash commands with Discord."""
        url = f"{DISCORD_API_BASE}/applications/{self._app_id}/commands"
        cmd_payload = [
            build_ask_command_definition(),
            build_fix_command_definition(),
            build_docs_command_definition(),
            build_pr_command_definition(),
        ]
        if self._discord_client is not None:
            resp = self._discord_client.put(url, json=cmd_payload, headers=self._discord_headers())
        else:
            with httpx.Client(timeout=15.0) as client:
                resp = client.put(url, json=cmd_payload, headers=self._discord_headers())
        resp.raise_for_status()
        return {"registered": len(cmd_payload)}

    def handle_interaction(self, interaction: dict[str, Any]) -> str:
        """Process a Discord INTERACTION_CREATE payload for `/ask`, `/fix`, `/pr`, or buttons."""
        interaction_id = str(interaction.get("id") or "")
        interaction_token = str(interaction.get("token") or "")
        interaction_type = interaction.get("type")
        data = interaction.get("data") or {}
        edit_url = (
            f"{DISCORD_API_BASE}/webhooks/{self._app_id}/{interaction_token}/messages/@original"
        )

        # Handle Discord button component clicks (type=3) for /pr approval/rejection
        if interaction_type == 3:
            custom_id = str(data.get("custom_id") or "")
            if not custom_id.startswith(("pr_approve:", "pr_reject:")):
                return ""
            ack_url = (
                f"{DISCORD_API_BASE}/interactions/{interaction_id}/{interaction_token}/callback"
            )
            self._post_discord(ack_url, {"type": 5})

            approved = custom_id.startswith("pr_approve:")
            proposal_id = custom_id.split(":", 1)[1]
            member_user = (interaction.get("member") or {}).get("user") or {}
            direct_user = interaction.get("user") or {}
            user_obj = member_user or direct_user
            user_ext = f"discord:{user_obj.get('id') or 'anonymous'}"

            if approved:
                self._patch_discord(
                    edit_url,
                    {
                        "content": (
                            f"Approved `{proposal_id}`. Running pre-change tests, applying patch, "
                            "and opening PR..."
                        ),
                        "components": [],
                    },
                )
            try:
                api_resp = self._post_api(
                    f"/api/v1/pr/{proposal_id}/approve",
                    {"approved": approved, "user_external_id": user_ext},
                )
                content = format_discord_pr_reply(api_resp)
            except Exception as exc:  # noqa: BLE001
                content = f"Failed to process `/pr` approval: {exc}"[:DISCORD_MESSAGE_LIMIT]
            self._patch_discord(edit_url, {"content": content, "components": []})
            return content

        cmd_name = data.get("name")
        if cmd_name not in {"ask", "fix", "docs", "pr"}:
            return ""

        # 1. Acknowledge immediately with deferred channel message (type=5)
        ack_url = f"{DISCORD_API_BASE}/interactions/{interaction_id}/{interaction_token}/callback"
        self._post_discord(ack_url, {"type": 5})

        if cmd_name == "docs":
            options_map = {
                str(opt["name"]): str(opt["value"])
                for opt in (data.get("options") or [])
                if isinstance(opt, dict) and "name" in opt and "value" in opt
            }
            member_user = (interaction.get("member") or {}).get("user") or {}
            direct_user = interaction.get("user") or {}
            user_obj = member_user or direct_user
            docs_body: dict[str, Any] = {
                "target": options_map.get("target", "README"),
                "user_external_id": f"discord:{user_obj.get('id') or 'anonymous'}",
            }
            if options_map.get("instructions"):
                docs_body["instructions"] = options_map["instructions"]
            if options_map.get("repository"):
                docs_body["repository"] = options_map["repository"]
            if options_map.get("branch"):
                docs_body["branch"] = options_map["branch"]
            components: list[dict[str, Any]] = []
            try:
                api_resp = self._post_api("/api/v1/docs/propose", docs_body)
                content = format_discord_docs_reply(api_resp)
                if api_resp.get("proposal_id"):
                    components = build_pr_approval_components(str(api_resp["proposal_id"]))
            except Exception as exc:  # noqa: BLE001
                content = f"Failed to process `/docs`: {exc}"[:DISCORD_MESSAGE_LIMIT]
            self._patch_discord(edit_url, {"content": content, "components": components})
            return content

        if cmd_name == "pr":
            options_map = {
                str(opt["name"]): str(opt["value"])
                for opt in (data.get("options") or [])
                if isinstance(opt, dict) and "name" in opt and "value" in opt
            }
            member_user = (interaction.get("member") or {}).get("user") or {}
            direct_user = interaction.get("user") or {}
            user_obj = member_user or direct_user
            pr_body: dict[str, Any] = {
                "task": options_map.get("task", ""),
                "user_external_id": f"discord:{user_obj.get('id') or 'anonymous'}",
            }
            if options_map.get("repository"):
                pr_body["repository"] = options_map["repository"]
            if options_map.get("branch"):
                pr_body["branch"] = options_map["branch"]
            if options_map.get("test_command"):
                pr_body["test_command"] = options_map["test_command"]
            components: list[dict[str, Any]] = []
            try:
                api_resp = self._post_api("/api/v1/pr/propose", pr_body)
                content = format_discord_pr_reply(api_resp)
                if api_resp.get("proposal_id"):
                    components = build_pr_approval_components(str(api_resp["proposal_id"]))
            except Exception as exc:  # noqa: BLE001
                content = f"Failed to process `/pr`: {exc}"[:DISCORD_MESSAGE_LIMIT]
            self._patch_discord(edit_url, {"content": content, "components": components})
            return content

        if cmd_name == "fix":
            options_map = {
                str(opt["name"]): str(opt["value"])
                for opt in (data.get("options") or [])
                if isinstance(opt, dict) and "name" in opt and "value" in opt
            }
            member_user = (interaction.get("member") or {}).get("user") or {}
            direct_user = interaction.get("user") or {}
            user_obj = member_user or direct_user
            fix_body: dict[str, Any] = {
                "error_input": options_map.get("error_input", ""),
                "user_external_id": f"discord:{user_obj.get('id') or 'anonymous'}",
            }
            if options_map.get("repository"):
                fix_body["repository"] = options_map["repository"]
            if options_map.get("branch"):
                fix_body["branch"] = options_map["branch"]
            if options_map.get("test_target"):
                fix_body["test_target"] = options_map["test_target"]
            try:
                api_resp = self._post_api("/api/v1/fix", fix_body)
                content = format_discord_fix_reply(api_resp)
            except Exception as exc:  # noqa: BLE001
                content = f"Failed to process `/fix`: {exc}"[:DISCORD_MESSAGE_LIMIT]
            edit_url = (
                f"{DISCORD_API_BASE}/webhooks/{self._app_id}/{interaction_token}/messages/@original"
            )
            self._patch_discord(edit_url, {"content": content})
            return content

        opts = extract_ask_options(interaction)
        ask_body: dict[str, Any] = {
            "question": opts["question"],
            "user_external_id": opts["user_external_id"],
            "channel_id": opts["channel_id"] or None,
        }
        if opts["repository"]:
            ask_body["repository"] = opts["repository"]
        if opts["branch"]:
            ask_body["branch"] = opts["branch"]
        if opts["path_filter"]:
            ask_body["path_filter"] = opts["path_filter"]

        try:
            api_resp = self._post_api("/api/v1/ask", ask_body)
            content = format_discord_ask_reply(api_resp)
        except Exception as exc:  # noqa: BLE001
            content = f"Failed to process `/ask`: {exc}"[:DISCORD_MESSAGE_LIMIT]

        edit_url = (
            f"{DISCORD_API_BASE}/webhooks/{self._app_id}/{interaction_token}/messages/@original"
        )
        self._patch_discord(edit_url, {"content": content})
        return content

    def _post_discord(self, url: str, payload: dict[str, Any]) -> None:
        if self._discord_client is not None:
            resp = self._discord_client.post(url, json=payload, headers=self._discord_headers())
        else:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(url, json=payload, headers=self._discord_headers())
        resp.raise_for_status()

    def _patch_discord(self, url: str, payload: dict[str, Any]) -> None:
        if self._discord_client is not None:
            resp = self._discord_client.patch(url, json=payload, headers=self._discord_headers())
        else:
            with httpx.Client(timeout=15.0) as client:
                resp = client.patch(url, json=payload, headers=self._discord_headers())
        resp.raise_for_status()

    def _post_api(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._api_base}{path}"
        if self._api_client is not None:
            resp = self._api_client.post(url, json=payload)
        else:
            with httpx.Client(timeout=60.0) as client:
                resp = client.post(url, json=payload)
        resp.raise_for_status()
        return dict(resp.json())

    async def run_gateway(self) -> None:
        """Connect to Discord Gateway v10 over WebSocket and dispatch `/ask` interactions."""
        import websockets

        self.register_commands()
        seq: int | None = None

        async with websockets.connect(DISCORD_GATEWAY_URL) as ws:
            hello = json.loads(await ws.recv())
            interval_ms = int((hello.get("d") or {}).get("heartbeat_interval", 41250))

            identify = {
                "op": 2,
                "d": {
                    "token": self._token,
                    "intents": 0,
                    "properties": {"os": "linux", "browser": "difflore", "device": "difflore"},
                },
            }
            await ws.send(json.dumps(identify))

            async def heartbeat_loop() -> None:
                while True:
                    await asyncio.sleep(interval_ms / 1000.0)
                    await ws.send(json.dumps({"op": 1, "d": seq}))

            hb_task = asyncio.create_task(heartbeat_loop())
            try:
                async for raw in ws:
                    event = json.loads(raw)
                    if event.get("s") is not None:
                        seq = int(event["s"])
                    if event.get("op") == 0 and event.get("t") == "INTERACTION_CREATE":
                        interaction = event.get("d") or {}
                        await asyncio.to_thread(self.handle_interaction, interaction)
            finally:
                hb_task.cancel()


def main(settings: Settings | None = None) -> None:
    """CLI entrypoint for running the Discord Gateway bot."""
    cfg = settings or get_settings()
    token = cfg.discord_bot_token.get_secret_value() if cfg.discord_bot_token else ""
    app_id = cfg.discord_application_id or ""
    bot = DiscordAskBot(
        bot_token=token,
        application_id=app_id,
        api_base_url=cfg.difflore_api_base_url,
    )
    asyncio.run(bot.run_gateway())


if __name__ == "__main__":
    main()

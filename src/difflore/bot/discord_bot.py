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
        root_cause = root_cause[: max(50, max_body)] + "..."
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
        answer = answer[: max(50, max_body)] + "..."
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
        """Register `/ask` and `/fix` global slash commands with Discord."""
        url = f"{DISCORD_API_BASE}/applications/{self._app_id}/commands"
        cmd_payload = [build_ask_command_definition(), build_fix_command_definition()]
        if self._discord_client is not None:
            resp = self._discord_client.put(url, json=cmd_payload, headers=self._discord_headers())
        else:
            with httpx.Client(timeout=15.0) as client:
                resp = client.put(url, json=cmd_payload, headers=self._discord_headers())
        resp.raise_for_status()
        return {"registered": len(cmd_payload)}

    def handle_interaction(self, interaction: dict[str, Any]) -> str:
        """Process a Discord INTERACTION_CREATE payload for `/ask` or `/fix`."""
        interaction_id = str(interaction.get("id") or "")
        interaction_token = str(interaction.get("token") or "")
        data = interaction.get("data") or {}
        cmd_name = data.get("name")
        if cmd_name not in {"ask", "fix"}:
            return ""

        # 1. Acknowledge immediately with deferred channel message (type=5)
        ack_url = f"{DISCORD_API_BASE}/interactions/{interaction_id}/{interaction_token}/callback"
        self._post_discord(ack_url, {"type": 5})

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

"""Unit tests for LLM adapters and Milestone 4 read-only tools."""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from difflore.agent.llm import (
    AnthropicLLMAdapter,
    DeterministicLLMAdapter,
    GeminiLLMAdapter,
    GroqLLMAdapter,
    LLMMessage,
    OllamaLLMAdapter,
    OpenAILLMAdapter,
    create_llm_adapter,
)
from difflore.core.config import Settings
from difflore.core.errors import ValidationError
from difflore.db.models import ActionClass
from difflore.tools.base import ToolExecutionContext, ToolResult, ToolSpec
from difflore.tools.registry import ReadOnlyToolRegistry, build_readonly_tool_registry

pytestmark = pytest.mark.unit


def _make_ctx(
    settings: Settings, *, repo_dir: Path | None = None, http_client: httpx.Client | None = None
) -> ToolExecutionContext:
    return ToolExecutionContext(
        request_id="req-unit-1",
        workspace_id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        repo_full_name="debkrm/difflore",
        branch_name="main",
        commit_sha="abcdef1234567890",
        repo_dir=repo_dir,
        settings=settings,
        http_client=http_client,
    )


def test_llm_adapters_with_mock_transports() -> None:
    def ollama_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        return httpx.Response(
            200,
            json={
                "model": "llama3.1:8b",
                "message": {"role": "assistant", "content": "ollama reply"},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 10,
                "eval_count": 5,
            },
        )

    ollama = OllamaLLMAdapter(client=httpx.Client(transport=httpx.MockTransport(ollama_handler)))
    res = ollama.generate([LLMMessage(role="user", content="hi")])
    assert res.content == "ollama reply"
    assert res.total_tokens == 15

    def openai_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer sk-test"
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-4o-mini",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "openai reply"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8},
            },
        )

    openai = OpenAILLMAdapter(
        api_key="sk-test",
        client=httpx.Client(transport=httpx.MockTransport(openai_handler)),
    )
    assert openai.generate([LLMMessage(role="user", content="hi")]).content == "openai reply"

    def anthropic_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer ant-test"
        assert "x-api-key" not in request.headers
        return httpx.Response(
            200,
            json={
                "id": "msg-test",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-4-6",
                "content": [{"type": "text", "text": "anthropic reply"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 9, "output_tokens": 4},
            },
        )

    anthropic = AnthropicLLMAdapter(
        api_key="ant-test",
        client=httpx.Client(transport=httpx.MockTransport(anthropic_handler)),
    )
    assert (
        anthropic.generate([LLMMessage(role="user", content="hi")], json_mode=True).content
        == "anthropic reply"
    )
    assert (
        DeterministicLLMAdapter()
        .generate([LLMMessage(role="user", content="hi")], json_mode=True)
        .provider
        == "deterministic"
    )

    def groq_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer gsk-test"
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "openai/gpt-oss-120b"
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-groq",
                "object": "chat.completion",
                "created": 1,
                "model": "openai/gpt-oss-120b",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": '{"ok": true}'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 11, "completion_tokens": 6},
            },
        )

    groq = GroqLLMAdapter(
        api_key="gsk-test",
        client=httpx.Client(transport=httpx.MockTransport(groq_handler)),
    )
    groq_res = groq.generate([LLMMessage(role="user", content="hi")], json_mode=True)
    assert groq_res.provider == "groq"
    assert groq_res.content == '{"ok": true}'
    assert groq_res.total_tokens == 17

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "AIza-test-key"
        assert "key=" not in str(request.url)
        assert request.url.path.endswith("/models/gemini-3.5-flash-lite:generateContent")
        body = json.loads(request.content.decode("utf-8"))
        assert body["systemInstruction"]["parts"][0]["text"] == "sys prompt"
        assert body["contents"][0]["role"] == "user"
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        return httpx.Response(
            200,
            json={
                "modelVersion": "gemini-2.5-flash-001",
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"text": "internal thought", "thought": True},
                                {"text": '{"answer": "gemini reply"}'},
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {"promptTokenCount": 14, "candidatesTokenCount": 7},
            },
        )

    gemini = GeminiLLMAdapter(
        api_key="AIza-test-key",
        client=httpx.Client(transport=httpx.MockTransport(gemini_handler)),
    )
    gemini_res = gemini.generate(
        [
            LLMMessage(role="system", content="sys prompt"),
            LLMMessage(role="user", content="hi"),
        ],
        json_mode=True,
    )
    assert gemini_res.provider == "gemini"
    assert gemini_res.model_version == "gemini-2.5-flash-001"
    assert gemini_res.content == '{"answer": "gemini reply"}'
    assert gemini_res.total_tokens == 21


def test_langchain_chat_model_adapter_with_fake_list_model() -> None:
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    from difflore.agent.llm import LangChainChatModelAdapter

    adapter = LangChainChatModelAdapter(
        provider="fake",
        model="fake-chat-v1",
        chat_model=FakeListChatModel(responses=['{"ok": true}']),
    )
    res = adapter.generate([LLMMessage(role="user", content="ping")])
    assert res.provider == "fake"
    assert res.model == "fake-chat-v1"
    assert res.content == '{"ok": true}'
    assert res.total_tokens >= 2


def test_create_llm_adapter_validation() -> None:
    cfg = Settings(llm_provider="deterministic")
    assert isinstance(create_llm_adapter(cfg), DeterministicLLMAdapter)

    custom_openai = create_llm_adapter(
        Settings(
            llm_provider="openai",
            openai_api_key="sk-test",
            openai_base_url="https://custom-openai.example/v1",
            openai_model="gpt-4o-mini",
        )
    )
    assert isinstance(custom_openai, OpenAILLMAdapter)
    assert custom_openai._base_url == "https://custom-openai.example/v1"

    with pytest.raises(ValidationError):
        create_llm_adapter(Settings(llm_provider="openai", openai_api_key=None))

    groq_adapter = create_llm_adapter(
        Settings(llm_provider="groq", groq_api_key="gsk-test", groq_model="openai/gpt-oss-120b")
    )
    assert isinstance(groq_adapter, GroqLLMAdapter)

    with pytest.raises(ValidationError):
        create_llm_adapter(Settings(llm_provider="groq", groq_api_key=None))

    gemini_adapter = create_llm_adapter(
        Settings(llm_provider="gemini", gemini_api_key="AIza-test", gemini_model="gemini-2.5-flash")
    )
    assert isinstance(gemini_adapter, GeminiLLMAdapter)

    with pytest.raises(ValidationError):
        create_llm_adapter(Settings(llm_provider="gemini", gemini_api_key=None))

    with pytest.raises(ValidationError):
        create_llm_adapter(Settings(llm_provider="unknown"))


def test_openai_adapter_includes_http_error_detail() -> None:
    from difflore.core.errors import ServiceUnavailableError

    def err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text='{"error":{"message":"rate limit exceeded"}}')

    adapter = OpenAILLMAdapter(
        api_key="sk-test",
        client=httpx.Client(transport=httpx.MockTransport(err_handler)),
        retry_backoff_seconds=0.0,
    )
    with pytest.raises(ServiceUnavailableError, match="rate limit exceeded"):
        adapter.generate([LLMMessage(role="user", content="hi")])


def test_discord_truncate_markdown_cleanly_closes_code_fences() -> None:
    from difflore.bot.discord_bot import DISCORD_MESSAGE_LIMIT, format_discord_ask_reply

    long_answer = "Intro text\n```python\n" + ("x = 1\n" * 450) + "```"
    reply = format_discord_ask_reply(
        {"repository": "org/repo", "answer": long_answer, "citations": []}
    )
    assert len(reply) <= DISCORD_MESSAGE_LIMIT
    assert reply.count("```") % 2 == 0


def test_readonly_registry_blocks_unregistered_and_mutating_tools(tmp_settings: Settings) -> None:
    registry = build_readonly_tool_registry()
    ctx = _make_ctx(tmp_settings)

    for forbidden in ("write_file", "apply_patch", "run_tests", "git_commit"):
        res = registry.execute(forbidden, {}, ctx)
        assert res.ok is False
        assert res.error_code == "tool_not_permitted"


def test_read_file_and_list_repository_safety(tmp_path: Path, tmp_settings: Settings) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text(
        "line1\nline2\nAPI_KEY=supersecretvalue123\n", encoding="utf-8"
    )
    (repo / ".env").write_text("SECRET=123456\n", encoding="utf-8")
    (repo / "logo.png").write_bytes(b"\x89PNG\r\n")

    registry = build_readonly_tool_registry()
    ctx = _make_ctx(tmp_settings, repo_dir=repo)

    listed = registry.execute("list_repository", {}, ctx)
    assert listed.ok is True
    assert "src/app.py" in listed.output
    assert ".env" not in listed.output

    read_ok = registry.execute(
        "read_file", {"file_path": "src/app.py", "start_line": 1, "end_line": 3}, ctx
    )
    assert read_ok.ok is True
    assert "line1" in read_ok.output
    assert "supersecretvalue123" not in read_ok.output
    assert "[REDACTED]" in read_ok.output
    assert len(read_ok.citations) == 1

    for bad_path in ("../../etc/passwd", ".env", "logo.png", ".git/config"):
        bad = registry.execute("read_file", {"file_path": bad_path}, ctx)
        assert bad.ok is False
        assert bad.error_code == "validation_error"


def test_get_git_history_and_ref_validation(tmp_path: Path, tmp_settings: Settings) -> None:
    repo = tmp_path / "gitrepo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo), check=True)
    (repo / "main.py").write_text("print('hi')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
    subprocess.run(
        ["git", "commit", "-m", "initial commit"], cwd=str(repo), check=True, capture_output=True
    )

    registry = build_readonly_tool_registry()
    ctx = _make_ctx(tmp_settings, repo_dir=repo)

    ok_res = registry.execute("get_git_history", {"branch": "main", "limit": 5}, ctx)
    assert ok_res.ok is True
    assert "initial commit" in ok_res.output

    bad_res = registry.execute("get_git_history", {"branch": "--exec=evil"}, ctx)
    assert bad_res.ok is False
    assert bad_res.error_code == "invalid_tool_input"


def test_search_web_disabled_and_enabled(tmp_settings: Settings) -> None:
    registry = build_readonly_tool_registry()

    disabled_ctx = _make_ctx(tmp_settings)
    res_disabled = registry.execute("search_web", {"query": "fastapi sse"}, disabled_ctx)
    assert res_disabled.ok is False
    assert res_disabled.error_code == "validation_error"

    tmp_settings.search_web_enabled = True

    def ddg_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "AbstractText": "FastAPI supports StreamingResponse.",
                "AbstractURL": "https://fastapi.tiangolo.com/",
                "RelatedTopics": [],
            },
        )

    enabled_ctx = _make_ctx(
        tmp_settings,
        http_client=httpx.Client(transport=httpx.MockTransport(ddg_handler)),
    )
    res_enabled = registry.execute("search_web", {"query": "fastapi sse"}, enabled_ctx)
    assert res_enabled.ok is True
    assert "StreamingResponse" in res_enabled.output


def test_tool_timeout_and_output_size_cap(tmp_settings: Settings) -> None:
    class _EmptyArgs(BaseModel):
        pass

    def _slow_tool(_args: _EmptyArgs, _ctx: ToolExecutionContext) -> ToolResult:
        time.sleep(1.0)
        return ToolResult(tool_name="slow", ok=True, output="done")

    def _huge_tool(_args: _EmptyArgs, _ctx: ToolExecutionContext) -> ToolResult:
        return ToolResult(tool_name="huge", ok=True, output="x" * 2048)

    tmp_settings.agent_tool_timeout_seconds = 0.2
    tmp_settings.agent_tool_max_output_bytes = 512

    registry = ReadOnlyToolRegistry(max_output_bytes=512, default_timeout=0.2)
    registry.register(
        ToolSpec(
            name="slow",
            description="slow",
            action_class=ActionClass.READ_ONLY,
            input_model=_EmptyArgs,
            timeout_seconds=0.2,
            max_output_bytes=512,
        ),
        _slow_tool,
    )
    registry.register(
        ToolSpec(
            name="huge",
            description="huge",
            action_class=ActionClass.READ_ONLY,
            input_model=_EmptyArgs,
            timeout_seconds=1.0,
            max_output_bytes=512,
        ),
        _huge_tool,
    )

    ctx = _make_ctx(tmp_settings)
    t0 = time.monotonic()
    slow_res = registry.execute("slow", {}, ctx)
    elapsed = time.monotonic() - t0
    assert slow_res.ok is False
    assert slow_res.error_code == "tool_timeout"
    assert elapsed < 0.5

    huge_res = registry.execute("huge", {}, ctx)
    assert huge_res.ok is True
    assert huge_res.truncated is True
    assert len(huge_res.output.encode("utf-8")) <= 512
    assert json.loads(json.dumps({"ok": huge_res.ok}))["ok"] is True

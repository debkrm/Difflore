"""LLM adapter interface and local/hosted provider implementations."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal, Protocol

import httpx

from difflore.core.config import Settings, get_settings
from difflore.core.errors import ServiceUnavailableError, ValidationError


def estimate_tokens(text: str) -> int:
    """Estimate token count conservatively (~4 chars per token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


@dataclass(frozen=True)
class LLMMessage:
    """Single chat message sent to an LLM adapter."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class LLMResponse:
    """Normalized LLM completion output with token accounting."""

    content: str
    prompt_tokens: int
    completion_tokens: int
    model: str
    provider: str

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class LLMAdapter(Protocol):
    """Protocol implemented by all local and hosted LLM adapters."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    def generate(
        self,
        messages: list[LLMMessage],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.1,
    ) -> LLMResponse: ...


class OllamaLLMAdapter:
    """Local Ollama-compatible chat completion adapter (free-build default)."""

    def __init__(
        self,
        *,
        base_url: str = "http://host.docker.internal:11434",
        model: str = "llama3.1:8b",
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._client = client

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model

    def generate(
        self,
        messages: list[LLMMessage],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.1,
    ) -> LLMResponse:
        payload = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "options": {
                "num_predict": max_tokens,
                "temperature": temperature,
            },
        }
        try:
            if self._client is not None:
                resp = self._client.post(f"{self._base_url}/api/chat", json=payload)
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.post(f"{self._base_url}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                f"Ollama request failed: {exc}",
                details={"provider": "ollama", "model": self._model},
            ) from exc

        content = str(data.get("message", {}).get("content", "")).strip()
        prompt_tokens = int(
            data.get("prompt_eval_count") or sum(estimate_tokens(m.content) for m in messages)
        )
        completion_tokens = int(data.get("eval_count") or estimate_tokens(content))
        return LLMResponse(
            content=content,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=self._model,
            provider="ollama",
        )


class OpenAILLMAdapter:
    """Optional OpenAI-compatible chat completion adapter."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._client = client

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return self._model

    def generate(
        self,
        messages: list[LLMMessage],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.1,
    ) -> LLMResponse:
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        try:
            if self._client is not None:
                resp = self._client.post(
                    f"{self._base_url}/chat/completions", json=payload, headers=headers
                )
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.post(
                        f"{self._base_url}/chat/completions", json=payload, headers=headers
                    )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            detail = ""
            if isinstance(exc, httpx.HTTPStatusError):
                detail = f" — {exc.response.text[:300]}"
            raise ServiceUnavailableError(
                f"OpenAI request failed: {exc}{detail}",
                details={"provider": "openai", "model": self._model},
            ) from exc

        choices = data.get("choices") or []
        content = str(choices[0].get("message", {}).get("content", "")).strip() if choices else ""
        usage = data.get("usage") or {}
        prompt_tokens = int(
            usage.get("prompt_tokens") or sum(estimate_tokens(m.content) for m in messages)
        )
        completion_tokens = int(usage.get("completion_tokens") or estimate_tokens(content))
        return LLMResponse(
            content=content,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=self._model,
            provider="openai",
        )


class AnthropicLLMAdapter:
    """Optional Anthropic-compatible messages adapter."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "claude-3-5-sonnet-latest",
        base_url: str = "https://api.anthropic.com/v1",
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._client = client

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def model_name(self) -> str:
        return self._model

    def generate(
        self,
        messages: list[LLMMessage],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.1,
    ) -> LLMResponse:
        system_parts = [m.content for m in messages if m.role == "system"]
        chat_messages = [
            {"role": m.role, "content": m.content} for m in messages if m.role != "system"
        ]
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
        }
        payload: dict[str, object] = {
            "model": self._model,
            "messages": chat_messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        try:
            if self._client is not None:
                resp = self._client.post(
                    f"{self._base_url}/messages", json=payload, headers=headers
                )
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.post(f"{self._base_url}/messages", json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                f"Anthropic request failed: {exc}",
                details={"provider": "anthropic", "model": self._model},
            ) from exc

        blocks = data.get("content") or []
        content = "".join(
            str(b.get("text", ""))
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text"
        ).strip()
        usage = data.get("usage") or {}
        prompt_tokens = int(
            usage.get("input_tokens") or sum(estimate_tokens(m.content) for m in messages)
        )
        completion_tokens = int(usage.get("output_tokens") or estimate_tokens(content))
        return LLMResponse(
            content=content,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=self._model,
            provider="anthropic",
        )


_CITATION_LINE_RE = re.compile(r"\[([^\[\]]+@[^\[\]]+:[^\[\]]+#L\d+-L\d+)\]")


class DeterministicLLMAdapter:
    """Deterministic local LLM adapter for offline testing and fallback synthesis."""

    def __init__(self, scripted_responses: list[str] | None = None) -> None:
        self._scripted = list(scripted_responses or [])
        self._call_index = 0

    @property
    def provider_name(self) -> str:
        return "deterministic"

    @property
    def model_name(self) -> str:
        return "difflore-deterministic-v1"

    def generate(
        self,
        messages: list[LLMMessage],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.1,
    ) -> LLMResponse:
        prompt_tokens = sum(estimate_tokens(m.content) for m in messages)
        if self._call_index < len(self._scripted):
            content = self._scripted[self._call_index]
            self._call_index += 1
        else:
            content = self._synthesize_from_messages(messages)

        completion_tokens = estimate_tokens(content)
        return LLMResponse(
            content=content,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=self.model_name,
            provider=self.provider_name,
        )

    def _synthesize_from_messages(self, messages: list[LLMMessage]) -> str:
        combined = "\n".join(m.content for m in messages)
        has_observation = "OBSERVATION [" in combined
        user_question = ""
        for m in reversed(messages):
            if m.role == "user":
                user_question = m.content.strip()
                break

        if not has_observation:
            query_line = user_question.splitlines()[0][:200] if user_question else "codebase"
            return json.dumps(
                {
                    "thought": "Search the indexed codebase for relevant implementation details.",
                    "action": "search_code",
                    "action_input": {"query": query_line, "top_k": 5},
                }
            )

        citations = _CITATION_LINE_RE.findall(combined)
        unique_citations: list[str] = []
        for cite in citations:
            formatted = f"[{cite}]"
            if formatted not in unique_citations:
                unique_citations.append(formatted)

        if not unique_citations:
            answer = (
                "Insufficient evidence was found in the indexed repository to answer this "
                "question with certainty. Confidence: low."
            )
            return json.dumps(
                {"thought": "No matching citations observed.", "final_answer": answer}
            )

        cite_str = ", ".join(unique_citations[:5])
        answer = (
            f"Based on the retrieved repository context ({cite_str}), the relevant "
            f"implementation is located at {unique_citations[0]}. "
            "Confidence: medium (grounded in retrieved repository chunks)."
        )
        return json.dumps({"thought": "Synthesizing grounded answer.", "final_answer": answer})


def create_llm_adapter(settings: Settings | None = None) -> LLMAdapter:
    """Instantiate the configured LLM adapter."""
    cfg = settings or get_settings()
    provider = cfg.llm_provider.strip().lower()

    if provider == "ollama":
        return OllamaLLMAdapter(
            base_url=cfg.ollama_base_url,
            model=cfg.ollama_model,
            timeout_seconds=cfg.llm_request_timeout_seconds,
        )
    if provider == "openai":
        if cfg.openai_api_key is None:
            raise ValidationError("OPENAI_API_KEY is required when LLM_PROVIDER=openai")
        return OpenAILLMAdapter(
            api_key=cfg.openai_api_key.get_secret_value(),
            model=cfg.openai_model,
            base_url=cfg.openai_base_url,
            timeout_seconds=cfg.llm_request_timeout_seconds,
        )
    if provider == "anthropic":
        if cfg.anthropic_api_key is None:
            raise ValidationError("ANTHROPIC_API_KEY is required when LLM_PROVIDER=anthropic")
        return AnthropicLLMAdapter(
            api_key=cfg.anthropic_api_key.get_secret_value(),
            model=cfg.anthropic_model,
            timeout_seconds=cfg.llm_request_timeout_seconds,
        )
    if provider in {"deterministic", "mock"}:
        return DeterministicLLMAdapter()

    raise ValidationError(
        f"Unsupported llm_provider: {cfg.llm_provider}",
        details={"llm_provider": cfg.llm_provider},
    )

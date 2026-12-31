"""LLM adapter interface and local/hosted provider implementations."""

from __future__ import annotations

import inspect
import json
import re
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx

from difflore.core.config import Settings, get_settings
from difflore.core.errors import ServiceUnavailableError, ValidationError
from difflore.core.logging import redact_secrets

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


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
    """Normalized LLM completion output with token accounting and telemetry."""

    content: str
    prompt_tokens: int
    completion_tokens: int
    model: str
    provider: str
    latency_ms: float = 0.0
    retries: int = 0
    model_version: str | None = None
    finish_reason: str | None = None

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
        json_mode: bool = False,
    ) -> LLMResponse: ...


def _parse_retry_after(header_value: str | None, *, cap_seconds: float = 10.0) -> float | None:
    if not header_value:
        return None
    try:
        delay = float(header_value.strip())
    except ValueError:
        return None
    if delay < 0:
        return None
    return min(delay, cap_seconds)


def _post_json_with_retries(
    *,
    provider: str,
    model: str,
    url: str,
    payload: dict[str, object],
    headers: dict[str, str] | None = None,
    timeout_seconds: float = 60.0,
    client: httpx.Client | None = None,
    max_retries: int = 2,
    retry_backoff_seconds: float = 0.25,
) -> tuple[dict[str, Any], int, float]:
    """POST JSON payload with bounded retries for 429/5xx/timeouts and secret-safe errors."""
    attempts = max(0, max_retries) + 1
    t0 = time.perf_counter()

    def _send(http_client: httpx.Client) -> httpx.Response:
        return http_client.post(url, json=payload, headers=headers)

    for attempt in range(attempts):
        try:
            if client is not None:
                resp = _send(client)
            else:
                with httpx.Client(timeout=timeout_seconds) as owned_client:
                    resp = _send(owned_client)
            resp.raise_for_status()
            data = resp.json()
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return dict(data), attempt, latency_ms
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            is_retryable = status_code in _RETRYABLE_STATUS_CODES
            if is_retryable and attempt < attempts - 1:
                retry_after = _parse_retry_after(exc.response.headers.get("Retry-After"))
                delay = (
                    retry_after
                    if retry_after is not None
                    else min(retry_backoff_seconds * (2**attempt), 5.0)
                )
                if delay > 0:
                    time.sleep(delay)
                continue
            detail = redact_secrets(exc.response.text[:300]) if exc.response is not None else ""
            err_type = "rate_limit" if status_code == 429 else "http_error"
            msg = redact_secrets(f"{provider} request failed: {exc}")
            if detail:
                msg = f"{msg} — {detail}"
            raise ServiceUnavailableError(
                msg,
                details={
                    "provider": provider.lower(),
                    "model": model,
                    "error_type": err_type,
                    "status_code": status_code,
                    "retries": attempt,
                },
            ) from exc
        except httpx.TimeoutException as exc:
            if attempt < attempts - 1:
                delay = min(retry_backoff_seconds * (2**attempt), 5.0)
                if delay > 0:
                    time.sleep(delay)
                continue
            raise ServiceUnavailableError(
                redact_secrets(f"{provider} request timed out: {exc}"),
                details={
                    "provider": provider.lower(),
                    "model": model,
                    "error_type": "timeout",
                    "retries": attempt,
                },
            ) from exc
        except httpx.HTTPError as exc:
            if attempt < attempts - 1:
                delay = min(retry_backoff_seconds * (2**attempt), 5.0)
                if delay > 0:
                    time.sleep(delay)
                continue
            raise ServiceUnavailableError(
                redact_secrets(f"{provider} request failed: {exc}"),
                details={
                    "provider": provider.lower(),
                    "model": model,
                    "error_type": "transport_error",
                    "retries": attempt,
                },
            ) from exc

    raise ServiceUnavailableError(
        f"{provider} request failed after {attempts} attempts",
        details={"provider": provider.lower(), "model": model, "error_type": "exhausted"},
    )


class OllamaLLMAdapter:
    """Local Ollama-compatible chat completion adapter (free-build default)."""

    def __init__(
        self,
        *,
        base_url: str = "http://host.docker.internal:11434",
        model: str = "llama3.1:8b",
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._client = client
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds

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
        json_mode: bool = False,
    ) -> LLMResponse:
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "options": {
                "num_predict": max_tokens,
                "temperature": temperature,
            },
        }
        if json_mode:
            payload["format"] = "json"

        data, retries, latency_ms = _post_json_with_retries(
            provider="Ollama",
            model=self._model,
            url=f"{self._base_url}/api/chat",
            payload=payload,
            timeout_seconds=self._timeout,
            client=self._client,
            max_retries=self._max_retries,
            retry_backoff_seconds=self._retry_backoff_seconds,
        )

        content = str((data.get("message") or {}).get("content", "")).strip()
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
            latency_ms=latency_ms,
            retries=retries,
            model_version=str(data.get("model") or self._model),
            finish_reason=str(data["done_reason"]) if data.get("done_reason") else None,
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
        provider: str = "openai",
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._client = client
        self._provider = provider
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return self._model

    def generate(
        self,
        messages: list[LLMMessage],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.1,
        json_mode: bool = False,
    ) -> LLMResponse:
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        data, retries, latency_ms = _post_json_with_retries(
            provider=self._provider.capitalize(),
            model=self._model,
            url=f"{self._base_url}/chat/completions",
            payload=payload,
            headers=headers,
            timeout_seconds=self._timeout,
            client=self._client,
            max_retries=self._max_retries,
            retry_backoff_seconds=self._retry_backoff_seconds,
        )

        choices = data.get("choices") or []
        first_choice = choices[0] if choices and isinstance(choices[0], dict) else {}
        content = str((first_choice.get("message") or {}).get("content") or "").strip()
        usage = data.get("usage") or {}
        prompt_tokens = int(
            usage.get("prompt_tokens") or sum(estimate_tokens(m.content) for m in messages)
        )
        completion_tokens = int(usage.get("completion_tokens") or estimate_tokens(content))
        finish_reason = (
            str(first_choice["finish_reason"]) if first_choice.get("finish_reason") else None
        )
        return LLMResponse(
            content=content,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=self._model,
            provider=self._provider,
            latency_ms=latency_ms,
            retries=retries,
            model_version=str(data.get("model") or self._model),
            finish_reason=finish_reason,
        )


class GroqLLMAdapter(OpenAILLMAdapter):
    """Hosted Groq inference adapter via Groq's OpenAI-compatible Chat Completions API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "openai/gpt-oss-120b",
        base_url: str = "https://api.groq.com/openai/v1",
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        super().__init__(
            api_key=api_key,
            model=model,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            client=client,
            provider="groq",
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
        )


class GeminiLLMAdapter:
    """Hosted Google Gemini adapter via the official Gemini REST generateContent API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._client = client
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return self._model

    def generate(
        self,
        messages: list[LLMMessage],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.1,
        json_mode: bool = False,
    ) -> LLMResponse:
        system_parts = [m.content for m in messages if m.role == "system" and m.content]
        contents = [
            {
                "role": "model" if m.role == "assistant" else "user",
                "parts": [{"text": m.content}],
            }
            for m in messages
            if m.role != "system"
        ]
        if not contents:
            contents = [{"role": "user", "parts": [{"text": " "}]}]

        generation_config: dict[str, object] = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
        if json_mode:
            generation_config["responseMimeType"] = "application/json"

        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": generation_config,
        }
        if system_parts:
            payload["system_instruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

        headers = {"x-goog-api-key": self._api_key}
        model_path = self._model.removeprefix("models/")
        url = f"{self._base_url}/models/{model_path}:generateContent"

        data, retries, latency_ms = _post_json_with_retries(
            provider="Gemini",
            model=self._model,
            url=url,
            payload=payload,
            headers=headers,
            timeout_seconds=self._timeout,
            client=self._client,
            max_retries=self._max_retries,
            retry_backoff_seconds=self._retry_backoff_seconds,
        )

        candidates = data.get("candidates") or []
        first_candidate = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
        parts = (first_candidate.get("content") or {}).get("parts") or []
        text_chunks = [
            str(p.get("text", ""))
            for p in parts
            if isinstance(p, dict) and not p.get("thought") and p.get("text")
        ]
        content = "".join(text_chunks).strip()

        usage = data.get("usageMetadata") or {}
        prompt_tokens = int(
            usage.get("promptTokenCount") or sum(estimate_tokens(m.content) for m in messages)
        )
        completion_tokens = int(usage.get("candidatesTokenCount") or estimate_tokens(content))
        finish_reason = (
            str(first_candidate["finishReason"]) if first_candidate.get("finishReason") else None
        )
        return LLMResponse(
            content=content,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=self._model,
            provider="gemini",
            latency_ms=latency_ms,
            retries=retries,
            model_version=str(data.get("modelVersion") or self._model),
            finish_reason=finish_reason,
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
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._client = client
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds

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
        json_mode: bool = False,
    ) -> LLMResponse:
        del (
            json_mode
        )  # Anthropic messages endpoint uses prompt/tool conventions rather than response_format.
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

        data, retries, latency_ms = _post_json_with_retries(
            provider="Anthropic",
            model=self._model,
            url=f"{self._base_url}/messages",
            payload=payload,
            headers=headers,
            timeout_seconds=self._timeout,
            client=self._client,
            max_retries=self._max_retries,
            retry_backoff_seconds=self._retry_backoff_seconds,
        )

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
            latency_ms=latency_ms,
            retries=retries,
            model_version=str(data.get("model") or self._model),
            finish_reason=str(data["stop_reason"]) if data.get("stop_reason") else None,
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
        json_mode: bool = False,
    ) -> LLMResponse:
        del json_mode  # Deterministic adapter always emits structured JSON when appropriate.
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
            model_version=self.model_name,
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


def supports_json_mode(adapter: object) -> bool:
    """Return True if an LLMAdapter's `generate` accepts `json_mode`."""
    generate_fn = getattr(adapter, "generate", None)
    if generate_fn is None:
        return False
    try:
        sig = inspect.signature(generate_fn)
    except (TypeError, ValueError):
        return False
    return "json_mode" in sig.parameters or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )


def extract_json_dict(text: str) -> dict[str, Any] | None:
    """Extract the first valid JSON object from text, safely handling nested braces."""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("{") and cleaned.endswith("}"):
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch == "{":
            try:
                parsed, _ = decoder.raw_decode(cleaned[idx:])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    return None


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
    if provider == "groq":
        if cfg.groq_api_key is None:
            raise ValidationError("GROQ_API_KEY is required when LLM_PROVIDER=groq")
        return GroqLLMAdapter(
            api_key=cfg.groq_api_key.get_secret_value(),
            model=cfg.groq_model,
            base_url=cfg.groq_base_url,
            timeout_seconds=cfg.llm_request_timeout_seconds,
        )
    if provider == "gemini":
        if cfg.gemini_api_key is None:
            raise ValidationError("GEMINI_API_KEY is required when LLM_PROVIDER=gemini")
        return GeminiLLMAdapter(
            api_key=cfg.gemini_api_key.get_secret_value(),
            model=cfg.gemini_model,
            base_url=cfg.gemini_base_url,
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

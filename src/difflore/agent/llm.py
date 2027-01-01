"""LangChain-backed LLM adapter interface and local/hosted provider implementations."""

from __future__ import annotations

import inspect
import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI

from difflore.core.config import Settings, get_settings
from difflore.core.errors import ServiceUnavailableError, ValidationError
from difflore.core.logging import redact_secrets

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_CITATION_LINE_RE = re.compile(r"\[([^\[\]]+@[^\[\]]+:[^\[\]]+#L\d+-L\d+)\]")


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


def _to_langchain_messages(messages: list[LLMMessage]) -> list[BaseMessage]:
    """Convert Difflore `LLMMessage` objects into LangChain message instances."""
    converted: list[BaseMessage] = []
    for msg in messages:
        if msg.role == "system":
            converted.append(SystemMessage(content=msg.content))
        elif msg.role == "assistant":
            converted.append(AIMessage(content=msg.content))
        else:
            converted.append(HumanMessage(content=msg.content))
    return converted


def _extract_ai_text(ai_message: AIMessage) -> str:
    """Extract normalized assistant text from a LangChain `AIMessage`."""
    text_attr = getattr(ai_message, "text", None)
    if isinstance(text_attr, str) and text_attr:
        return text_attr
    content = ai_message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if item.get("thought") is True or item.get("type") == "thinking":
                    continue
                if "text" in item and item["text"]:
                    parts.append(str(item["text"]))
        return "".join(parts)
    return str(content or "")


def _iter_exception_chain(exc: BaseException) -> Iterable[BaseException]:
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        yield cur
        cur = cur.__cause__ or cur.__context__


def _classify_provider_error(
    exc: BaseException,
) -> tuple[bool, int | None, float | None, str, str]:
    """Return `(retryable, status_code, retry_after, error_type, detail)` from SDK errors."""
    is_timeout = False
    is_transport = False
    status_code: int | None = None
    retry_after: float | None = None
    response_detail = ""

    for err in _iter_exception_chain(exc):
        cls_names = {cls.__name__.lower() for cls in type(err).__mro__}
        if isinstance(err, (httpx.TimeoutException, TimeoutError)) or any(
            "timeout" in cname for cname in cls_names
        ):
            is_timeout = True
        if isinstance(err, httpx.TransportError) or (
            ("transporterror" in cls_names or any("connection" in cname for cname in cls_names))
            and status_code is None
        ):
            is_transport = True

        if status_code is None:
            raw_code = getattr(err, "status_code", None)
            if raw_code is None:
                raw_code = getattr(err, "code", None)
            if isinstance(raw_code, int) and raw_code > 0:
                status_code = raw_code

        resp = getattr(err, "response", None)
        if resp is not None:
            if status_code is None:
                resp_code = getattr(resp, "status_code", None)
                if isinstance(resp_code, int):
                    status_code = resp_code
            if retry_after is None:
                headers = getattr(resp, "headers", None)
                if headers is not None and hasattr(headers, "get"):
                    retry_after = _parse_retry_after(headers.get("Retry-After"))
            if not response_detail:
                raw_text = getattr(resp, "text", None)
                if isinstance(raw_text, str) and raw_text.strip():
                    response_detail = redact_secrets(raw_text[:300])

    if is_timeout:
        return True, status_code, retry_after, "timeout", response_detail
    if status_code is not None:
        err_type = "rate_limit" if status_code == 429 else "http_error"
        return (
            status_code in _RETRYABLE_STATUS_CODES,
            status_code,
            retry_after,
            err_type,
            response_detail,
        )
    if is_transport:
        return True, None, retry_after, "transport_error", response_detail
    return False, None, retry_after, "http_error", response_detail


def _build_anthropic_http_client(client: httpx.Client | None) -> Any:
    """Adapt `httpx.Client` only when the installed Anthropic SDK requires `httpx2`."""
    if client is None or getattr(client, "_transport", None) is None:
        return None
    try:
        import httpx2
    except ImportError:
        return client

    base_transport = client._transport

    class _HttpxToHttpx2Transport(httpx2.BaseTransport):
        def handle_request(self, request: httpx2.Request) -> httpx2.Response:
            bridged_req = httpx.Request(
                request.method,
                str(request.url),
                headers=list(request.headers.raw),
                content=request.content,
            )
            bridged_resp = base_transport.handle_request(bridged_req)
            return httpx2.Response(
                bridged_resp.status_code,
                headers=list(bridged_resp.headers.raw),
                content=bridged_resp.read(),
            )

    return httpx2.Client(transport=_HttpxToHttpx2Transport())


def _strip_gemini_api_version(base_url: str) -> str:
    cleaned = base_url.rstrip("/")
    for suffix in ("/v1beta", "/v1"):
        if cleaned.endswith(suffix):
            return cleaned[: -len(suffix)]
    return cleaned


class LangChainChatModelAdapter:
    """Shared adapter bridging any LangChain `BaseChatModel` to `LLMAdapter`."""

    def __init__(
        self,
        *,
        provider: str,
        model: str,
        chat_model: BaseChatModel,
        base_url: str | None = None,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        self._provider = provider.strip().lower()
        self._model = model
        self._chat_model = chat_model
        self._base_url = base_url.rstrip("/") if base_url else None
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def chat_model(self) -> BaseChatModel:
        return self._chat_model

    def _prepare_model_and_kwargs(
        self,
        *,
        max_tokens: int,
        temperature: float,
        json_mode: bool,
    ) -> tuple[BaseChatModel, dict[str, Any]]:
        """Return per-call chat model instance and `invoke()` keyword arguments."""
        del max_tokens, temperature, json_mode
        return self._chat_model, {}

    def generate(
        self,
        messages: list[LLMMessage],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.1,
        json_mode: bool = False,
    ) -> LLMResponse:
        """Invoke the LangChain chat model with bounded retries and secret-safe errors."""
        lc_messages = _to_langchain_messages(messages)
        prompt_fallback = sum(estimate_tokens(m.content) for m in messages)
        attempts = max(0, self._max_retries) + 1
        t0 = time.perf_counter()

        for attempt in range(attempts):
            try:
                model_call, invoke_kwargs = self._prepare_model_and_kwargs(
                    max_tokens=max_tokens,
                    temperature=temperature,
                    json_mode=json_mode,
                )
                raw_result = model_call.invoke(lc_messages, **invoke_kwargs)
                ai_msg = (
                    raw_result
                    if isinstance(raw_result, AIMessage)
                    else AIMessage(content=str(raw_result))
                )
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                content = _extract_ai_text(ai_msg)

                usage = getattr(ai_msg, "usage_metadata", None) or {}
                resp_meta = getattr(ai_msg, "response_metadata", None) or {}
                token_usage = resp_meta.get("token_usage") or {}

                prompt_tokens = int(
                    usage.get("input_tokens")
                    or token_usage.get("prompt_tokens")
                    or token_usage.get("input_tokens")
                    or prompt_fallback
                )
                completion_tokens = int(
                    usage.get("output_tokens")
                    or token_usage.get("completion_tokens")
                    or token_usage.get("output_tokens")
                    or estimate_tokens(content)
                )
                model_version = str(
                    resp_meta.get("model_name") or resp_meta.get("model") or self._model
                )
                finish_raw = (
                    resp_meta.get("finish_reason")
                    or resp_meta.get("stop_reason")
                    or resp_meta.get("done_reason")
                )
                finish_reason = str(finish_raw) if finish_raw else None

                return LLMResponse(
                    content=content,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    model=self._model,
                    provider=self._provider,
                    latency_ms=latency_ms,
                    retries=attempt,
                    model_version=model_version,
                    finish_reason=finish_reason,
                )
            except ServiceUnavailableError:
                raise
            except Exception as exc:  # noqa: BLE001
                retryable, status_code, retry_after, err_type, detail = _classify_provider_error(
                    exc
                )
                if retryable and attempt < attempts - 1:
                    delay = (
                        retry_after
                        if retry_after is not None
                        else min(self._retry_backoff_seconds * (2**attempt), 5.0)
                    )
                    if delay > 0:
                        time.sleep(delay)
                    continue

                if err_type == "timeout":
                    msg = redact_secrets(f"{self._provider} request timed out: {exc}")
                else:
                    msg = redact_secrets(f"{self._provider} request failed: {exc}")
                    if detail and detail not in msg:
                        msg = f"{msg} — {detail}"

                details: dict[str, Any] = {
                    "provider": self._provider,
                    "model": self._model,
                    "error_type": err_type,
                    "retries": attempt,
                }
                if status_code is not None:
                    details["status_code"] = status_code
                raise ServiceUnavailableError(msg, details=details) from exc

        raise ServiceUnavailableError(
            f"{self._provider} request failed after {attempts} attempts",
            details={"provider": self._provider, "model": self._model, "error_type": "exhausted"},
        )


class OllamaLLMAdapter(LangChainChatModelAdapter):
    """Local Ollama-compatible chat completion adapter backed by LangChain `ChatOllama`."""

    def __init__(
        self,
        *,
        base_url: str = "http://host.docker.internal:11434",
        model: str = "llama3.1:8b",
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
        chat_model: BaseChatModel | None = None,
    ) -> None:
        cleaned_url = base_url.rstrip("/")
        if chat_model is None:
            client_kwargs: dict[str, Any] = {"timeout": timeout_seconds}
            if client is not None and getattr(client, "_transport", None) is not None:
                client_kwargs["transport"] = client._transport
            chat_model = ChatOllama(
                model=model,
                base_url=cleaned_url,
                validate_model_on_init=False,
                client_kwargs=client_kwargs,
            )
        super().__init__(
            provider="ollama",
            model=model,
            chat_model=chat_model,
            base_url=cleaned_url,
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
        )

    def _prepare_model_and_kwargs(
        self,
        *,
        max_tokens: int,
        temperature: float,
        json_mode: bool,
    ) -> tuple[BaseChatModel, dict[str, Any]]:
        if isinstance(self._chat_model, ChatOllama):
            cloned = self._chat_model.model_copy(
                update={
                    "num_predict": max_tokens,
                    "temperature": temperature,
                    "format": "json" if json_mode else None,
                }
            )
            return cloned, {}
        return self._chat_model, {}


class OpenAILLMAdapter(LangChainChatModelAdapter):
    """Hosted OpenAI-compatible chat completion adapter backed by LangChain `ChatOpenAI`."""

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
        chat_model: BaseChatModel | None = None,
    ) -> None:
        cleaned_url = base_url.rstrip("/")
        if chat_model is None:
            chat_model = ChatOpenAI(
                model=model,
                openai_api_key=api_key,
                openai_api_base=cleaned_url,
                request_timeout=timeout_seconds,
                max_retries=0,
                http_client=client,
            )
        super().__init__(
            provider=provider,
            model=model,
            chat_model=chat_model,
            base_url=cleaned_url,
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
        )

    def _prepare_model_and_kwargs(
        self,
        *,
        max_tokens: int,
        temperature: float,
        json_mode: bool,
    ) -> tuple[BaseChatModel, dict[str, Any]]:
        if isinstance(self._chat_model, ChatOpenAI):
            kwargs: dict[str, Any] = {"max_tokens": max_tokens, "temperature": temperature}
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            return self._chat_model, kwargs
        return self._chat_model, {}


class _TelemetryChatGroq(ChatGroq):
    """Preserve served `model` identifier from Groq responses in `response_metadata`."""

    def _create_chat_result(self, response: Any, params: dict[str, Any]) -> Any:
        result = super()._create_chat_result(response, params)
        served_model = (
            response.get("model")
            if isinstance(response, dict)
            else getattr(response, "model", None)
        )
        if served_model and result.llm_output is not None:
            result.llm_output["model_name"] = str(served_model)
        return result


class GroqLLMAdapter(LangChainChatModelAdapter):
    """Hosted Groq chat completion adapter backed by LangChain `ChatGroq`."""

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
        chat_model: BaseChatModel | None = None,
    ) -> None:
        cleaned_url = base_url.rstrip("/")
        if chat_model is None:
            groq_base = cleaned_url.removesuffix("/openai/v1")
            chat_model = _TelemetryChatGroq(
                model=model,
                groq_api_key=api_key,
                groq_api_base=groq_base,
                request_timeout=timeout_seconds,
                max_retries=0,
                http_client=client,
            )
        super().__init__(
            provider="groq",
            model=model,
            chat_model=chat_model,
            base_url=cleaned_url,
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
        )

    def _prepare_model_and_kwargs(
        self,
        *,
        max_tokens: int,
        temperature: float,
        json_mode: bool,
    ) -> tuple[BaseChatModel, dict[str, Any]]:
        if isinstance(self._chat_model, ChatGroq):
            kwargs: dict[str, Any] = {"max_tokens": max_tokens, "temperature": temperature}
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            return self._chat_model, kwargs
        return self._chat_model, {}


class GeminiLLMAdapter(LangChainChatModelAdapter):
    """Hosted Gemini chat completion adapter backed by LangChain `ChatGoogleGenerativeAI`."""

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
        chat_model: BaseChatModel | None = None,
    ) -> None:
        cleaned_url = base_url.rstrip("/")
        if chat_model is None:
            client_args: dict[str, Any] | None = None
            if client is not None and getattr(client, "_transport", None) is not None:
                client_args = {"transport": client._transport}
            chat_model = ChatGoogleGenerativeAI(
                model=model,
                google_api_key=api_key,
                base_url=_strip_gemini_api_version(cleaned_url),
                timeout=timeout_seconds,
                max_retries=0,
                client_args=client_args,
            )
        super().__init__(
            provider="gemini",
            model=model,
            chat_model=chat_model,
            base_url=cleaned_url,
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
        )

    def _prepare_model_and_kwargs(
        self,
        *,
        max_tokens: int,
        temperature: float,
        json_mode: bool,
    ) -> tuple[BaseChatModel, dict[str, Any]]:
        if isinstance(self._chat_model, ChatGoogleGenerativeAI):
            kwargs: dict[str, Any] = {
                "max_output_tokens": max_tokens,
                "temperature": temperature,
            }
            if json_mode:
                kwargs["response_mime_type"] = "application/json"
            return self._chat_model, kwargs
        return self._chat_model, {}


class AnthropicLLMAdapter(LangChainChatModelAdapter):
    """Hosted Anthropic Messages adapter backed by LangChain `ChatAnthropic`."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "claude-sonnet-4-6",
        base_url: str = "https://api.anthropic.com/v1",
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
        chat_model: BaseChatModel | None = None,
    ) -> None:
        cleaned_url = base_url.rstrip("/")
        if chat_model is None:
            anthropic_base = cleaned_url.removesuffix("/v1")
            chat_model = ChatAnthropic(
                model=model,
                anthropic_api_key=api_key,
                anthropic_api_url=anthropic_base,
                default_request_timeout=timeout_seconds,
                max_retries=0,
                http_client=_build_anthropic_http_client(client),
            )
        super().__init__(
            provider="anthropic",
            model=model,
            chat_model=chat_model,
            base_url=cleaned_url,
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
        )

    def _prepare_model_and_kwargs(
        self,
        *,
        max_tokens: int,
        temperature: float,
        json_mode: bool,
    ) -> tuple[BaseChatModel, dict[str, Any]]:
        del json_mode  # Anthropic uses prompt instructions without a separate JSON flag.
        if isinstance(self._chat_model, ChatAnthropic):
            return self._chat_model, {"max_tokens": max_tokens, "temperature": temperature}
        return self._chat_model, {}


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

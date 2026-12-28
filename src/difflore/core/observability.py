"""Lightweight Prometheus metrics, trace/span context, and structured audit logging."""

from __future__ import annotations

import logging
import threading
import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy.orm import Session

from difflore.core.logging import redact_secrets, request_id_var
from difflore.db.models import AuditEvent

audit_logger = logging.getLogger("difflore.audit")

trace_id_var: ContextVar[str | None] = ContextVar("trace_id", default=None)
span_id_var: ContextVar[str | None] = ContextVar("span_id", default=None)


@contextmanager
def start_span(name: str, *, trace_id: str | None = None) -> Iterator[tuple[str, str]]:
    """Bind a trace_id and fresh span_id to the current execution context."""
    active_trace = trace_id or trace_id_var.get() or uuid.uuid4().hex
    new_span = uuid.uuid4().hex[:16]
    t_token = trace_id_var.set(active_trace)
    s_token = span_id_var.set(new_span)
    try:
        yield active_trace, new_span
    finally:
        span_id_var.reset(s_token)
        trace_id_var.reset(t_token)


class MetricsRegistry:
    """Thread-safe in-process metrics registry rendering Prometheus text format."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._hist_sum: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._hist_count: dict[tuple[str, tuple[tuple[str, str], ...]], int] = defaultdict(int)
        self._help: dict[str, tuple[str, str]] = {}

    def _norm_labels(self, labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
        if not labels:
            return ()
        return tuple(sorted((str(k), str(v)) for k, v in labels.items()))

    def inc_counter(
        self,
        name: str,
        value: float = 1.0,
        *,
        labels: dict[str, str] | None = None,
        help_text: str = "",
    ) -> None:
        key = (name, self._norm_labels(labels))
        with self._lock:
            self._help.setdefault(name, ("counter", help_text or name))
            self._counters[key] += value

    def set_gauge(
        self,
        name: str,
        value: float,
        *,
        labels: dict[str, str] | None = None,
        help_text: str = "",
    ) -> None:
        key = (name, self._norm_labels(labels))
        with self._lock:
            self._help.setdefault(name, ("gauge", help_text or name))
            self._gauges[key] = value

    def observe(
        self,
        name: str,
        value: float,
        *,
        labels: dict[str, str] | None = None,
        help_text: str = "",
    ) -> None:
        key = (name, self._norm_labels(labels))
        with self._lock:
            self._help.setdefault(name, ("summary", help_text or name))
            self._hist_sum[key] += value
            self._hist_count[key] += 1

    def _format_labels(self, labels: tuple[tuple[str, str], ...]) -> str:
        if not labels:
            return ""
        parts = []
        for k, v in labels:
            escaped = v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            parts.append(f'{k}="{escaped}"')
        return "{" + ",".join(parts) + "}"

    def sync_counter_to_redis(
        self,
        redis_client: object | None,
        name: str,
        value: float = 1.0,
        *,
        labels: dict[str, str] | None = None,
    ) -> None:
        """Best-effort increment of a shared Redis hash counter for cross-process metrics."""
        if redis_client is None or not hasattr(redis_client, "hincrbyfloat"):
            return
        field = f"{name}{self._format_labels(self._norm_labels(labels))}"
        try:
            redis_client.hincrbyfloat("difflore:metrics:counters", field, float(value))
        except Exception:
            pass

    def sync_summary_to_redis(
        self,
        redis_client: object | None,
        name: str,
        value: float,
        *,
        labels: dict[str, str] | None = None,
    ) -> None:
        """Best-effort update of a shared Redis summary (_sum/_count) for cross-process metrics."""
        if redis_client is None or not hasattr(redis_client, "hincrbyfloat"):
            return
        lbl = self._format_labels(self._norm_labels(labels))
        try:
            redis_client.hincrbyfloat("difflore:metrics:summary_sum", f"{name}{lbl}", float(value))
            redis_client.hincrbyfloat("difflore:metrics:summary_count", f"{name}{lbl}", 1.0)
        except Exception:
            pass

    def _read_redis_hash(self, redis_client: object | None, key: str) -> dict[str, float]:
        if redis_client is None or not hasattr(redis_client, "hgetall"):
            return {}
        out: dict[str, float] = {}
        try:
            raw_map = redis_client.hgetall(key) or {}
            for k_raw, v_raw in raw_map.items():
                k = k_raw.decode("utf-8") if isinstance(k_raw, bytes) else str(k_raw)
                out[k] = float(v_raw.decode("utf-8") if isinstance(v_raw, bytes) else v_raw)
        except Exception:
            return {}
        return out

    def render_prometheus(self, redis_client: object | None = None) -> str:
        """Render all recorded metrics (plus shared Redis worker metrics) in Prometheus format."""
        lines: list[str] = []
        shared_counters = self._read_redis_hash(redis_client, "difflore:metrics:counters")
        shared_sum = self._read_redis_hash(redis_client, "difflore:metrics:summary_sum")
        shared_count = self._read_redis_hash(redis_client, "difflore:metrics:summary_count")

        with self._lock:
            emitted_headers: set[str] = set()

            def _emit_header(metric_name: str, default_type: str = "untyped") -> None:
                if metric_name not in emitted_headers:
                    m_type, m_help = self._help.get(metric_name, (default_type, metric_name))
                    lines.append(f"# HELP {metric_name} {m_help}")
                    lines.append(f"# TYPE {metric_name} {m_type}")
                    emitted_headers.add(metric_name)

            seen_counter_keys: set[str] = set()
            for (name, labels), val in sorted(self._counters.items()):
                _emit_header(name, "counter")
                formatted = f"{name}{self._format_labels(labels)}"
                seen_counter_keys.add(formatted)
                lines.append(f"{formatted} {val}")

            for formatted, val in sorted(shared_counters.items()):
                if formatted not in seen_counter_keys:
                    base_name = formatted.split("{", 1)[0]
                    _emit_header(base_name, "counter")
                    lines.append(f"{formatted} {val}")

            for (name, labels), val in sorted(self._gauges.items()):
                _emit_header(name, "gauge")
                lines.append(f"{name}{self._format_labels(labels)} {val}")

            seen_summary_keys: set[str] = set()
            for (name, labels), total in sorted(self._hist_sum.items()):
                _emit_header(name, "summary")
                lbl = self._format_labels(labels)
                formatted = f"{name}{lbl}"
                seen_summary_keys.add(formatted)
                lines.append(f"{name}_sum{lbl} {total}")
                lines.append(f"{name}_count{lbl} {self._hist_count[(name, labels)]}")

            for formatted, total in sorted(shared_sum.items()):
                if formatted not in seen_summary_keys:
                    base_name = formatted.split("{", 1)[0]
                    lbl = formatted[len(base_name) :]
                    _emit_header(base_name, "summary")
                    lines.append(f"{base_name}_sum{lbl} {total}")
                    lines.append(f"{base_name}_count{lbl} {int(shared_count.get(formatted, 0))}")

        return "\n".join(lines) + ("\n" if lines else "")


metrics_registry = MetricsRegistry()


def record_audit_event(
    db: Session,
    *,
    tool_name: str,
    action_class: str,
    target_summary: str,
    outcome: str,
    workspace_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    repository_id: uuid.UUID | None = None,
    branch: str | None = None,
    commit_sha: str | None = None,
    conversation_id: uuid.UUID | None = None,
    approval_id: uuid.UUID | None = None,
    approved_by_user_id: uuid.UUID | None = None,
    artifact_refs: list[str] | None = None,
    duration_ms: int = 0,
    request_id: str | None = None,
) -> AuditEvent:
    """Persist an immutable AuditEvent and emit a structured JSON audit log entry."""
    req_id = request_id or request_id_var.get() or uuid.uuid4().hex
    safe_summary = redact_secrets(target_summary)
    event = AuditEvent(
        request_id=req_id,
        workspace_id=workspace_id,
        user_id=user_id,
        repository_id=repository_id,
        branch=branch,
        commit_sha=commit_sha,
        conversation_id=conversation_id,
        tool_name=tool_name,
        action_class=action_class,
        approval_id=approval_id,
        approved_by_user_id=approved_by_user_id,
        target_summary=safe_summary,
        outcome=outcome,
        artifact_refs=artifact_refs or [],
        duration_ms=duration_ms,
    )
    db.add(event)
    db.commit()
    db.refresh(event)

    audit_logger.info(
        "Audit event recorded",
        extra={
            "event_type": "audit",
            "request_id": req_id,
            "trace_id": trace_id_var.get(),
            "tool_name": tool_name,
            "action_class": action_class,
            "outcome": outcome,
            "workspace_id": str(workspace_id) if workspace_id else None,
            "user_id": str(user_id) if user_id else None,
            "repository_id": str(repository_id) if repository_id else None,
            "commit_sha": commit_sha,
            "duration_ms": duration_ms,
        },
    )
    return event

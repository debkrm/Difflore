"""Application configuration management for Difflore."""

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _read_secret_file(path: Path) -> str | None:
    if path.is_file():
        value = path.read_text(encoding="utf-8").strip()
        return value or None
    return None


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and optional `.env` file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    difflore_env: str = Field(default="development")
    difflore_log_level: str = Field(default="INFO")
    difflore_api_host: str = Field(default="0.0.0.0")
    difflore_api_port: int = Field(default=8000, ge=1, le=65535)
    difflore_version: str = Field(default="1.2.0")
    difflore_readiness_timeout_seconds: float = Field(default=2.0, gt=0.0)

    # PostgreSQL
    database_url: str = Field(
        default="postgresql+psycopg://difflore:difflore@postgres:5432/difflore"
    )

    # Redis & RQ Worker
    redis_url: str = Field(default="redis://redis:6379/0")
    rq_queue_name: str = Field(default="difflore-default")
    rate_limit_requests_per_minute: int = Field(default=120, ge=1)
    rate_limit_window_seconds: int = Field(default=60, ge=1)

    # Qdrant Vector & BM25 Store
    qdrant_url: str = Field(default="http://qdrant:6333")
    qdrant_collection_name: str = Field(default="difflore_chunks")

    # LLM & Embedding Adapters (free-build local defaults)
    llm_provider: str = Field(default="ollama")
    ollama_base_url: str = Field(default="http://host.docker.internal:11434")
    ollama_model: str = Field(default="llama3.1:8b")
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    openai_model: str = Field(default="gpt-4o-mini")
    anthropic_model: str = Field(default="claude-3-5-sonnet-latest")
    groq_base_url: str = Field(default="https://api.groq.com/openai/v1")
    groq_model: str = Field(default="openai/gpt-oss-120b")
    gemini_base_url: str = Field(default="https://generativelanguage.googleapis.com/v1beta")
    gemini_model: str = Field(default="gemini-3.5-flash-lite")
    llm_request_timeout_seconds: float = Field(default=120.0, gt=1.0)
    embedding_provider: str = Field(default="hash")
    embedding_model: str = Field(default="BAAI/bge-small-en-v1.5")
    embedding_dimension: int | None = Field(default=None, ge=16)

    # Read-Only Agent & /ask (Milestone 4)
    agent_max_steps: int = Field(default=6, ge=1, le=20)
    agent_token_budget: int = Field(default=12000, ge=500)
    agent_tool_timeout_seconds: float = Field(default=5.0, gt=0.1)
    agent_tool_max_output_bytes: int = Field(default=32768, ge=512)
    agent_memory_max_messages: int = Field(default=20, ge=2, le=100)
    search_web_enabled: bool = Field(default=False)

    # Retrieval & Caching (Milestone 3)
    retrieval_default_top_k: int = Field(default=8, ge=1, le=100)
    retrieval_context_char_budget: int = Field(default=16000, ge=500)
    retrieval_cache_ttl_seconds: int = Field(default=300, ge=0)
    embedding_cache_ttl_seconds: int = Field(default=86400, ge=0)

    # Optional Hosted LLM Credentials
    openai_api_key: SecretStr | None = Field(default=None)
    anthropic_api_key: SecretStr | None = Field(default=None)
    groq_api_key: SecretStr | None = Field(default=None)
    gemini_api_key: SecretStr | None = Field(default=None)

    # Discord Gateway Bot
    discord_bot_token: SecretStr | None = Field(default=None)
    discord_application_id: str | None = Field(default=None)
    difflore_api_base_url: str = Field(default="http://127.0.0.1:8000")

    # GitHub Integration
    github_token: SecretStr | None = Field(default=None)
    github_webhook_secret: SecretStr | None = Field(default=None)
    github_api_base_url: str = Field(default="https://api.github.com")

    # Safe Code Changes & /pr (Milestone 6)
    pr_test_timeout_seconds: float = Field(default=30.0, gt=0.5, le=300.0)
    pr_test_max_memory_mb: int = Field(default=4096, ge=128)
    pr_test_max_cpu_seconds: int = Field(default=30, ge=1)
    pr_tool_max_output_bytes: int = Field(default=65536, ge=1024)
    pr_push_enabled: bool = Field(default=True)
    pr_approval_ttl_seconds: int = Field(default=3600, ge=60, le=86400)

    # Local Mounted Artifact Volume
    artifact_storage_path: Path = Field(default=Path("./artifacts"))

    # MCP Server & External GitHub MCP Integration (Milestone 8)
    mcp_server_name: str = Field(default="difflore-mcp")
    mcp_server_version: str = Field(default="1.2.0")
    mcp_protocol_version: str = Field(default="2024-11-05")
    mcp_auth_tokens: SecretStr | None = Field(default=None)
    mcp_github_enabled: bool = Field(default=True)
    mcp_github_external_url: str | None = Field(default=None)

    # Repository Ingestion & Chunking (Milestone 2)
    ingestion_max_file_size_bytes: int = Field(default=512_000, ge=1024)
    ingestion_clone_timeout_seconds: int = Field(default=120, ge=5)
    ingestion_fallback_chunk_lines: int = Field(default=120, ge=10)
    ingestion_fallback_overlap_lines: int = Field(default=20, ge=0)
    ingestion_allow_local_clone: bool = Field(default=False)

    # Production Hardening, Auth, Rate Limits, Retention & DR (Milestone 9)
    auth_enabled: bool = Field(default=False)
    auth_secret_key: SecretStr = Field(default=SecretStr("difflore-dev-insecure-change-me"))
    auth_bootstrap_secret: SecretStr | None = Field(default=None)
    auth_token_ttl_seconds: int = Field(default=86400, ge=60)
    secrets_dir: Path = Field(default=Path("/run/secrets"))
    rate_limit_user_requests_per_minute: int = Field(default=60, ge=1)
    rate_limit_workspace_requests_per_minute: int = Field(default=300, ge=1)
    worker_retry_backoff_seconds: int = Field(default=10, ge=1)
    worker_dlq_alert_threshold: int = Field(default=10, ge=1)
    retention_days_conversations: int = Field(default=90, ge=1)
    retention_days_jobs: int = Field(default=30, ge=1)
    retention_days_usage: int = Field(default=90, ge=1)
    retention_days_audit_events: int = Field(default=365, ge=1)
    difflore_domain: str = Field(default="localhost")

    @field_validator(
        "embedding_dimension",
        "openai_api_key",
        "anthropic_api_key",
        "groq_api_key",
        "gemini_api_key",
        "discord_bot_token",
        "discord_application_id",
        "github_token",
        "github_webhook_secret",
        "mcp_auth_tokens",
        "mcp_github_external_url",
        "auth_bootstrap_secret",
        mode="before",
    )
    @classmethod
    def _empty_string_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _load_file_secrets(self) -> "Settings":
        """Load secret fields from `<ENV>_FILE` or `<secrets_dir>`, overriding placeholders."""
        secret_fields = (
            "auth_secret_key",
            "auth_bootstrap_secret",
            "openai_api_key",
            "anthropic_api_key",
            "groq_api_key",
            "gemini_api_key",
            "discord_bot_token",
            "github_token",
            "github_webhook_secret",
            "mcp_auth_tokens",
        )
        for field_name in secret_fields:
            env_file_path = os.environ.get(f"{field_name.upper()}_FILE")
            candidate: str | None = None
            if env_file_path:
                candidate = _read_secret_file(Path(env_file_path))
            if candidate is None and self.secrets_dir:
                candidate = _read_secret_file(self.secrets_dir / field_name)
            if candidate is not None:
                object.__setattr__(self, field_name, SecretStr(candidate))

        insecure_defaults = {
            "difflore-dev-insecure-change-me",
            "replace-with-32-byte-random-secret",
        }
        if self.difflore_env.lower() == "production" and not self.auth_enabled:
            raise ValueError("auth_enabled must be True when difflore_env=production")
        if self.auth_enabled:
            if self.auth_secret_key.get_secret_value() in insecure_defaults:
                raise ValueError(
                    "auth_secret_key must be set to a strong secret when auth_enabled=True"
                )
            bootstrap_val = (
                self.auth_bootstrap_secret.get_secret_value()
                if self.auth_bootstrap_secret is not None
                else None
            )
            if not bootstrap_val or bootstrap_val == "replace-with-bootstrap-secret":
                raise ValueError(
                    "auth_bootstrap_secret must be set to a strong secret when auth_enabled=True"
                )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()

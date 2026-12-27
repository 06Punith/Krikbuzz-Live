from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_async_database_url(url: str) -> str:
    """Normalize managed PostgreSQL URLs (Railway/Render/Heroku) for asyncpg."""
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://") :]
    return url


_WEAK_SECRET_MARKERS = (
    "change-me",
    "changeme",
    "dev-only",
    "example",
    "placeholder",
    "secret-key",
)


class Settings(BaseSettings):
    """Application configuration loaded from environment variables.

    Values are validated at startup. Security-critical defaults are intentionally
    empty so the app fails loudly instead of running with a known secret.
    """

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Krikbuzz Live API"
    app_version: str = "0.1.0"
    environment: Literal["local", "test", "staging", "production"] = "local"
    debug: bool = False
    log_level: str = "INFO"

    api_prefix: str = "/api"
    secret_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=120, ge=5, le=10080)
    jwt_issuer: str = "krikbuzz-live"
    jwt_audience: str = "krikbuzz-fans"

    database_url: str = (
        "postgresql+asyncpg://krikbuzz:krikbuzz_local_dev@localhost:55432/krikbuzz"
    )
    redis_url: str = "redis://localhost:56379/0"

    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    trust_proxy_headers: bool = False

    auth_rate_limit_attempts: int = Field(default=10, ge=1, le=1000)
    auth_rate_limit_window_seconds: int = Field(default=60, ge=1, le=86400)

    # Moderated fan chat (Phase 4). Rate limiting counts every attempt that
    # reaches the chat handler, including attempts later rejected by moderation.
    chat_rate_limit_messages: int = Field(default=5, ge=1, le=1000)
    chat_rate_limit_window_seconds: int = Field(default=10, ge=1, le=86400)

    # Real AI moderation provider. The key is required for chat to work; when it
    # is missing or the provider fails, moderation fails closed with HTTP 503.
    ai_provider: Literal["gemini", "groq"] = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = Field(default="gemini-3.6-flash", min_length=1, max_length=120)
    gemini_api_base_url: str = Field(
        default="https://generativelanguage.googleapis.com/v1beta",
        min_length=1,
        max_length=240,
    )
    gemini_timeout_seconds: float = Field(default=8.0, gt=0, le=60)
    # Additional attempts after the first request on transient failures.
    gemini_max_retries: int = Field(default=2, ge=0, le=5)

    # Groq OpenAI-compatible provider (optional).
    groq_api_key: str = ""
    groq_model: str = Field(default="allam-2-7b", min_length=1, max_length=120)
    groq_api_base_url: str = Field(
        default="https://api.groq.com/openai/v1",
        min_length=1,
        max_length=240,
    )
    groq_timeout_seconds: float = Field(default=8.0, gt=0, le=60)
    groq_max_retries: int = Field(default=2, ge=0, le=5)

    # The simulator must persist a delivery at least every 3 seconds.
    simulator_interval_seconds: float = Field(default=2.5, gt=0, le=3.0)
    simulator_lease_ttl_seconds: float = Field(default=10.0, gt=2.0, le=60.0)
    simulator_retry_seconds: float = Field(default=1.0, gt=0, le=30.0)

    # Transactional outbox publisher (Phase 3) and WebSocket fan-out.
    outbox_poll_interval_seconds: float = Field(default=0.1, gt=0, le=5.0)
    outbox_batch_size: int = Field(default=200, ge=1, le=1000)
    outbox_retry_seconds: float = Field(default=1.0, gt=0, le=30.0)

    # Grounded AI worker (Phase 5). Jobs are claimed with a renewable database
    # lease; provider failures fall back to labelled deterministic text while
    # unexpected job errors retry with exponential backoff up to max attempts.
    ai_worker_poll_interval_seconds: float = Field(default=0.25, gt=0, le=30.0)
    ai_worker_lease_seconds: float = Field(default=30.0, gt=1.0, le=600.0)
    ai_worker_retry_seconds: float = Field(default=2.0, gt=0, le=120.0)
    ai_worker_max_attempts: int = Field(default=3, ge=1, le=20)

    # Ask-the-Match endpoint: per-user rolling-window limiter (Redis, fail
    # closed) and bounded question length.
    ask_rate_limit_requests: int = Field(default=10, ge=1, le=1000)
    ask_rate_limit_window_seconds: int = Field(default=60, ge=1, le=86400)
    ask_max_question_length: int = Field(default=500, ge=10, le=500)
    # Maximum live events buffered per WebSocket during replay/backpressure.
    websocket_buffer_limit: int = Field(default=1000, ge=1, le=10000)
    # Redis Pub/Sub channels are global per Redis server, so allow a prefix to
    # isolate environments that share Redis (e.g. tests use a separate prefix).
    realtime_channel_prefix: str = Field(
        default="krikbuzz:match",
        min_length=1,
        max_length=80,
        pattern=r"^[A-Za-z0-9_-]+(?::[A-Za-z0-9_-]+)*$",
    )

    @field_validator("database_url")
    @classmethod
    def _normalize_database_url(cls, value: str) -> str:
        return normalize_async_database_url(value)

    def validate_runtime(self) -> None:
        """Fail fast on unsafe runtime configuration.

        Called when the API starts (not by maintenance scripts that only need the
        database URL). Production refuses placeholder secrets and debug mode.
        """
        if len(self.secret_key) < 32:
            raise RuntimeError(
                "SECRET_KEY must be at least 32 characters. Generate one with "
                'python -c "import secrets; print(secrets.token_urlsafe(48))".'
            )
        lowered = self.secret_key.lower()
        if any(marker in lowered for marker in _WEAK_SECRET_MARKERS):
            raise RuntimeError(
                "SECRET_KEY looks like a placeholder. Generate a unique secret."
            )
        if self.environment == "production":
            if self.debug:
                raise RuntimeError("DEBUG must be false in production.")
            if any(origin.strip() == "*" for origin in self.cors_origins):
                raise RuntimeError(
                    "Wildcard CORS origins are not allowed in production."
                )
            if self.jwt_algorithm != "HS256":
                raise RuntimeError("Only HS256 is supported by this deployment.")


@lru_cache
def get_settings() -> Settings:
    return Settings()

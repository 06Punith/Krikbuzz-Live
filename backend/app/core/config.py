from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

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

    # The simulator must persist a delivery at least every 3 seconds.
    simulator_interval_seconds: float = Field(default=2.5, gt=0, le=3.0)
    simulator_lease_ttl_seconds: float = Field(default=10.0, gt=2.0, le=60.0)
    simulator_retry_seconds: float = Field(default=1.0, gt=0, le=30.0)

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

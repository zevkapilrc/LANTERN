from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./data/lantern.db"
    artifacts_dir: Path = Path("./artifacts")
    api_prefix: str = "/api/v1"
    debug: bool = False
    max_import_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    max_import_records: int = Field(default=10_000, gt=0)
    ai_provider: str | None = None
    ai_model: str | None = Field(default=None, min_length=1, max_length=240)
    groq_api_key: SecretStr | None = None
    ai_timeout_seconds: int = Field(default=30, ge=1, le=180)
    ai_max_output_tokens: int = Field(default=2_048, ge=1, le=16_384)
    ai_temperature: float = Field(default=0.2, ge=0, le=2)
    ai_context_char_limit: int = Field(default=32_000, ge=1_000, le=100_000)
    ai_rate_limit_attempts: int = Field(default=10, ge=1, le=100)
    ai_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3_600)
    ai_daily_request_limit: int = Field(default=100, ge=1, le=100_000)
    ai_monthly_request_limit: int = Field(default=3_000, ge=1, le=1_000_000)
    ai_daily_token_limit: int = Field(default=500_000, ge=1, le=100_000_000)
    ai_monthly_token_limit: int = Field(default=5_000_000, ge=1, le=1_000_000_000)
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    @field_validator("ai_provider", mode="before")
    @classmethod
    def normalize_empty_ai_provider(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    model_config = SettingsConfigDict(
        env_prefix="LANTERN_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()

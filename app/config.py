from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="KOMMUNE_SAKER_",
        extra="ignore",
    )

    data_dir: Path = Path("./data")
    elements_base_url: str = "https://prod02.elementscloud.no/publikum"
    elements_tenant: str = "944383565_PROD-944383565"
    user_agent: str = "kommune-saker/0.1 (user-initiated local application)"
    request_delay_seconds: float = 1.0
    history_days: int = 30
    ai_provider: Literal["copilot", "ollama"] = "copilot"
    copilot_command: str = "copilot"
    copilot_model: str | None = None
    copilot_timeout_seconds: int = 600
    copilot_max_context_chars: int = 60_000
    copilot_max_chars_per_case: int = 6_000
    copilot_max_meeting_chars: int = 16_000
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    ollama_model: str = "qwen3:14b"
    # Ollama's default context window is small (often 4096 tokens).
    ollama_max_context_chars: int = 9_000
    app_timezone: str = "Europe/Oslo"

    @field_validator("copilot_model", mode="before")
    @classmethod
    def use_economy_model_when_empty(
        cls, value: object
    ) -> object:
        if value is None or (
            isinstance(value, str) and not value.strip()
        ):
            return None
        return value

    @property
    def database_path(self) -> Path:
        return self.data_dir / "kommune_saker.db"


settings = Settings()


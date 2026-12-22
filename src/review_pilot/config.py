"""Typed, validated configuration loaded from environment variables / .env."""

from __future__ import annotations

from functools import lru_cache

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    # Credentials
    groq_api_key: SecretStr | None = Field(default=None, validation_alias="GROQ_API_KEY")
    github_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("GITHUB_MCP_KEY", "GITHUB_TOKEN"),
        description="GitHub PAT used to authenticate against the GitHub MCP server.",
    )

    # Model / agent behaviour
    model: str = Field(default="openai/gpt-oss-20b", validation_alias="REVIEW_PILOT_MODEL")
    temperature: float = 0.2
    max_iterations: int = Field(default=10, ge=1, le=50)
    max_tool_chars: int = Field(default=6000, ge=500)
    step_delay_seconds: float = Field(default=1.0, ge=0)
    llm_max_retries: int = Field(default=4, ge=0)

    # GitHub MCP
    github_mcp_url: str = "https://api.githubcopilot.com/mcp/"
    write_tool: str = "pull_request_review_write"

    # Server
    api_key: SecretStr | None = Field(
        default=None, description="If set, /v1/* endpoints require this in X-API-Key."
    )
    webhook_secret: SecretStr | None = Field(default=None, description="GitHub webhook secret (HMAC-SHA256).")
    max_concurrent_reviews: int = Field(default=2, ge=1)
    auto_post_webhook_reviews: bool = True
    log_level: str = "WARNING"

    def require_groq_key(self) -> str:
        if not self.groq_api_key or not self.groq_api_key.get_secret_value().strip():
            raise ValueError("GROQ_API_KEY is missing or empty (set it in the environment or .env)")
        return self.groq_api_key.get_secret_value().strip()

    def require_github_token(self) -> str:
        if not self.github_token or not self.github_token.get_secret_value().strip():
            raise ValueError(
                "GITHUB_MCP_KEY (or GITHUB_TOKEN) is missing or empty (set it in the environment or .env)"
            )
        return self.github_token.get_secret_value().strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()

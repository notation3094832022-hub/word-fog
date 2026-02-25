"""Configuration management — loads from .env file with fail-closed validation."""

import logging
import sys

from pydantic import field_validator
from pydantic_settings import BaseSettings

log = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env file.

    All secrets are mandatory — the application refuses to start without them
    (fail-closed principle, OWASP Secure Defaults).
    """

    # ── Notion ──────────────────────────────────────────────────
    notion_api_key: str
    notion_parent_page_id: str
    # Auto-populated after the database is first created
    notion_database_id: str = ""

    # ── LLM (OpenAI-compatible) ─────────────────────────────────
    llm_api_key: str
    llm_model: str = "gpt-4o"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_timeout_seconds: int = 60  # per-request timeout for LLM calls

    # ── Server ──────────────────────────────────────────────────
    host: str = "0.0.0.0"
    port: int = 8000

    # ── Security ────────────────────────────────────────────────
    # Bearer token required by iOS Shortcut to call /capture
    api_bearer_token: str

    # Rate limiting (requests per window)
    rate_limit: str = "30/minute"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}

    # ── Validators — fail-closed on empty / placeholder secrets ─
    @field_validator("notion_api_key", "llm_api_key", "api_bearer_token")
    @classmethod
    def _reject_placeholder_secrets(cls, v: str, info) -> str:  # noqa: N805
        stripped = v.strip()
        if not stripped or stripped.startswith("xxx") or stripped == "CHANGE_ME":
            raise ValueError(
                f"{info.field_name} looks like a placeholder — "
                "set a real value in .env before starting the server."
            )
        return stripped

    @field_validator("notion_parent_page_id")
    @classmethod
    def _validate_page_id_format(cls, v: str) -> str:
        """Notion page IDs are 32-hex-char UUIDs (with or without dashes)."""
        clean = v.replace("-", "").strip()
        if len(clean) != 32 or not all(c in "0123456789abcdef" for c in clean.lower()):
            raise ValueError(
                f"notion_parent_page_id '{v}' does not look like a valid "
                "Notion page ID (expected 32 hex characters)."
            )
        return v.strip()


def _load_settings() -> Settings:
    """Load settings with graceful error reporting on misconfiguration."""
    try:
        return Settings()  # type: ignore[call-arg]
    except Exception as exc:
        # Do NOT leak the full traceback to stdout —
        # it may contain partial secret values from the .env file.
        log.critical("❌ Configuration error — refusing to start: %s", exc)
        sys.exit(1)


settings: Settings = _load_settings()

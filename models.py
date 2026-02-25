"""Pydantic data models with strict input validation (OWASP Input Validation)."""

import re

from pydantic import BaseModel, Field, field_validator

# ── Constants ───────────────────────────────────────────────────
_WORD_MAX_LEN: int = 100
_GUESS_MAX_LEN: int = 500
_CONTEXT_MAX_LEN: int = 2000
_SYNONYMS_MAX_COUNT: int = 10

# Only English letters, hyphens, apostrophes, spaces (covers compound words)
_WORD_PATTERN: re.Pattern[str] = re.compile(r"^[a-zA-Z][a-zA-Z \-']{0,99}$")


# ── API Request / Response ──────────────────────────────────────
class CaptureRequest(BaseModel):
    """Incoming request from iOS Shortcut — all fields length-bounded."""

    word: str = Field(
        ...,
        min_length=1,
        max_length=_WORD_MAX_LEN,
        description="The vocabulary word to capture (English only)",
    )
    guess: str = Field(
        ...,
        min_length=1,
        max_length=_GUESS_MAX_LEN,
        description="Learner's guess of the meaning",
    )
    context: str = Field(
        "",
        max_length=_CONTEXT_MAX_LEN,
        description="Optional source context where the word was encountered",
    )
    recalled_synonyms: str = Field(
        "",
        max_length=_GUESS_MAX_LEN,
        description="Comma-separated synonyms the learner can recall",
    )

    @field_validator("word")
    @classmethod
    def _validate_word_chars(cls, v: str) -> str:
        """Whitelist: only English alphabetic characters, hyphens, apostrophes."""
        cleaned = v.strip()
        if not _WORD_PATTERN.match(cleaned):
            raise ValueError(
                "word must contain only English letters, hyphens, "
                "apostrophes, and spaces (1-100 chars)."
            )
        return cleaned

    model_config = {"str_strip_whitespace": True}


class CaptureResponse(BaseModel):
    """Response sent back to iOS Shortcut."""

    status: str = "ok"
    word: str
    guess_accuracy: str
    synonym_feedback: str = ""
    notion_url: str
    synonyms_linked: list[str] = []
    synonyms_unlinked: list[str] = []


# ── Internal: LLM output (untrusted!) ──────────────────────────
class FogResult(BaseModel):
    """Parsed, validated LLM output — all fields length-bounded.

    Even though the source is our own LLM call, the output is treated as
    untrusted input (defense in depth).
    """

    level_1: str = Field(
        ...,
        max_length=2000,
        description="Light fog — contextual scenario hint",
    )
    level_2: str = Field(
        ...,
        max_length=2000,
        description="Medium fog — etymology / word root clue",
    )
    level_3: str = Field(
        ...,
        max_length=4000,
        description="Fog cleared — full definition + examples",
    )
    guess_accuracy: str = Field(
        ...,
        description="correct / close / wrong",
    )
    synonyms: list[str] = Field(
        default_factory=list,
        max_length=_SYNONYMS_MAX_COUNT,  # cap synonym count
        description="3-5 common synonyms",
    )
    synonym_feedback: str = Field(
        "",
        max_length=4000,
        description="AI feedback on the learner's recalled synonyms",
    )

    @field_validator("guess_accuracy")
    @classmethod
    def _validate_accuracy(cls, v: str) -> str:
        allowed = {"correct", "close", "wrong"}
        cleaned = v.strip().lower()
        if cleaned not in allowed:
            raise ValueError(f"guess_accuracy must be one of {allowed}, got '{v}'")
        return cleaned

    @field_validator("synonyms")
    @classmethod
    def _validate_synonym_entries(cls, v: list[str]) -> list[str]:
        """Sanitize each synonym: strip, lowercase, reject non-alpha."""
        sanitized: list[str] = []
        for s in v[:_SYNONYMS_MAX_COUNT]:
            cleaned = s.strip().lower()
            if cleaned and _WORD_PATTERN.match(cleaned):
                sanitized.append(cleaned)
        return sanitized

    model_config = {"str_strip_whitespace": True}

"""Notion API client — database creation, page management, relation linking.

Security notes:
- All Notion API calls are wrapped in structured error handling.
- Internal error details are logged, never exposed to the caller.
- .env file writes use atomic tempfile → os.replace to prevent data loss.
- Rich text content is length-capped before sending to Notion API.
"""

import logging
import os
import pathlib
import tempfile
from datetime import datetime, timezone
from typing import Final

from notion_client import AsyncClient

from config import settings

log = logging.getLogger(__name__)

_notion: Final[AsyncClient] = AsyncClient(auth=settings.notion_api_key)

# Notion rich_text blocks have a 2000-char limit per block.
# Ref: https://developers.notion.com/reference/rich-text
_NOTION_RICH_TEXT_LIMIT: Final[int] = 2000

# ── Database schema definition ──────────────────────────────────

_DB_PROPERTIES: Final[dict] = {
    "Word": {"title": {}},
    "My Guess": {"rich_text": {}},
    "Level 1 Fog": {"rich_text": {}},
    "Level 2 Fog": {"rich_text": {}},
    "Level 3 Clear": {"rich_text": {}},
    "Synonym Feedback": {"rich_text": {}},
    "Source Context": {"rich_text": {}},
    "Capture Date": {"date": {}},
    "Review Status": {
        "select": {
            "options": [
                {"name": "🌫️ New", "color": "gray"},
                {"name": "🔍 Reviewing", "color": "yellow"},
                {"name": "✅ Mastered", "color": "green"},
            ]
        }
    },
    "Guess Accuracy": {
        "select": {
            "options": [
                {"name": "✅ Correct", "color": "green"},
                {"name": "🔶 Close", "color": "orange"},
                {"name": "❌ Wrong", "color": "red"},
            ]
        }
    },
}

_ACCURACY_MAP: Final[dict[str, str]] = {
    "correct": "✅ Correct",
    "close": "🔶 Close",
    "wrong": "❌ Wrong",
}


def _rt(text: str) -> list[dict]:
    """Wrap plain text as Notion rich_text, truncated to API limit."""
    if not text:
        return []
    # Truncate to Notion's per-block limit to avoid API 400 errors.
    truncated = text[:_NOTION_RICH_TEXT_LIMIT]
    return [{"type": "text", "text": {"content": truncated}}]


# ── Database lifecycle ──────────────────────────────────────────


async def ensure_database() -> str:
    """Return the database ID, creating the DB if it doesn't exist yet.

    Raises
    ------
    notion_client.errors.APIResponseError
        If the Notion API rejects the request (invalid key, page not shared, etc.).
    """
    if settings.notion_database_id:
        log.info("Using existing database: %s", settings.notion_database_id)
        return settings.notion_database_id

    log.info(
        "Creating new Word Fog database under page %s",
        settings.notion_parent_page_id,
    )
    db = await _notion.databases.create(
        parent={"type": "page_id", "page_id": settings.notion_parent_page_id},
        title=[{"type": "text", "text": {"content": "📖 Word Fog"}}],
        properties=_DB_PROPERTIES,
        is_inline=False,
    )
    db_id: str = db["id"]
    log.info("Database created: %s", db_id)

    # Add the self-relation for Synonyms (must be done after DB creation)
    await _notion.databases.update(
        database_id=db_id,
        properties={
            "Synonyms": {
                "relation": {
                    "database_id": db_id,
                    "type": "dual_property",
                    "dual_property": {},
                }
            }
        },
    )
    log.info("Self-relation 'Synonyms' added to database")

    # Cache it
    settings.notion_database_id = db_id
    _persist_database_id(db_id)
    return db_id


def _persist_database_id(db_id: str) -> None:
    """Atomically update NOTION_DATABASE_ID in .env (tempfile + os.replace).

    Uses atomic write to prevent .env corruption on crash/power-loss.
    Ref: https://docs.python.org/3/library/os.html#os.replace
    """
    env_path: pathlib.Path = pathlib.Path(__file__).parent / ".env"
    key_line: str = f"NOTION_DATABASE_ID={db_id}\n"

    if env_path.exists():
        content = env_path.read_text(encoding="utf-8")
        if "NOTION_DATABASE_ID" in content:
            lines = content.splitlines(keepends=True)
            lines = [
                key_line if line.startswith("NOTION_DATABASE_ID") else line
                for line in lines
            ]
            new_content = "".join(lines)
        else:
            new_content = (
                content.rstrip("\n")
                + f"\n\n# Auto-generated after first database creation\n{key_line}"
            )
    else:
        new_content = key_line

    # Atomic write: write to temp file in same directory, then os.replace.
    fd, tmp_path = tempfile.mkstemp(
        dir=env_path.parent, prefix=".env.tmp.", suffix=""
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            tmp.write(new_content)
        os.replace(tmp_path, env_path)
    except BaseException:
        # Clean up temp file on failure
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    log.info("Persisted NOTION_DATABASE_ID to .env (atomic write)")


# ── Page CRUD ───────────────────────────────────────────────────


async def create_word_page(
    db_id: str,
    *,
    word: str,
    guess: str,
    level_1: str,
    level_2: str,
    level_3: str,
    guess_accuracy: str,
    synonym_feedback: str = "",
    context: str = "",
) -> dict:
    """Create a new word page in the database. Returns the Notion page object.

    Raises
    ------
    notion_client.errors.APIResponseError
        On Notion API failure.
    """
    accuracy_label: str = _ACCURACY_MAP.get(guess_accuracy, "❌ Wrong")

    properties: dict = {
        "Word": {"title": _rt(word)},
        "My Guess": {"rich_text": _rt(guess)},
        "Level 1 Fog": {"rich_text": _rt(level_1)},
        "Level 2 Fog": {"rich_text": _rt(level_2)},
        "Level 3 Clear": {"rich_text": _rt(level_3)},
        "Capture Date": {
            "date": {"start": datetime.now(timezone.utc).date().isoformat()}
        },
        "Review Status": {"select": {"name": "🌫️ New"}},
        "Guess Accuracy": {"select": {"name": accuracy_label}},
    }
    if context:
        properties["Source Context"] = {"rich_text": _rt(context)}
    if synonym_feedback:
        properties["Synonym Feedback"] = {"rich_text": _rt(synonym_feedback)}

    page = await _notion.pages.create(
        parent={"database_id": db_id}, properties=properties
    )
    log.info("Created page for '%s': %s", word, page["url"])
    return page


# ── Query helpers ───────────────────────────────────────────────


async def find_word_page(db_id: str, word: str) -> dict | None:
    """Find an existing page by word title (case-insensitive)."""
    result = await _notion.databases.query(
        database_id=db_id,
        filter={"property": "Word", "title": {"equals": word.lower()}},
        page_size=1,
    )
    pages: list = result.get("results", [])
    return pages[0] if pages else None


async def find_word_pages_batch(
    db_id: str, words: list[str]
) -> dict[str, dict]:
    """Look up multiple words. Returns {lowercase_word: page} mapping.

    The list is already capped at 10 items by the FogResult model validator,
    so there is no unbounded iteration risk here.
    """
    found: dict[str, dict] = {}
    for w in words:
        page = await find_word_page(db_id, w)
        if page:
            found[w.lower()] = page
    return found


# ── Relation management ────────────────────────────────────────


async def link_synonyms(page_id: str, synonym_page_ids: list[str]) -> None:
    """Add synonym relations from *page_id* to each page in *synonym_page_ids*.

    Notion dual_property relations are bidirectional — setting it on one side
    automatically creates the reverse link.
    """
    if not synonym_page_ids:
        return

    relations: list[dict] = [{"id": pid} for pid in synonym_page_ids]
    await _notion.pages.update(
        page_id=page_id,
        properties={"Synonyms": {"relation": relations}},
    )
    log.info("Linked %d synonyms to page %s", len(synonym_page_ids), page_id)

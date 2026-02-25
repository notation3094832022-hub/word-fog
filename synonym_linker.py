"""Synonym linker — finds existing words in Notion and creates relations.

Security: iteration is bounded by the upstream FogResult.synonyms validator
(max 10 items). Errors are logged but do not crash the main capture flow.
"""

import logging

import notion_service

log = logging.getLogger(__name__)


async def link_synonyms_for_page(
    db_id: str,
    page_id: str,
    synonyms: list[str],
) -> tuple[list[str], list[str]]:
    """Look up *synonyms* in the database and link any that already exist.

    This function is fault-tolerant: if linking fails, it logs the error
    and returns partial results instead of propagating the exception.

    Returns
    -------
    linked : list[str]
        Synonym words that were found and linked.
    unlinked : list[str]
        Synonym words that are not yet in the database.
    """
    if not synonyms:
        return [], []

    log.info("Looking up %d synonyms in database: %s", len(synonyms), synonyms)

    try:
        found: dict[str, dict] = await notion_service.find_word_pages_batch(
            db_id, synonyms
        )
    except Exception:
        log.exception("Failed to query synonyms — skipping synonym linking")
        return [], list(synonyms)

    linked_words: list[str] = list(found.keys())
    unlinked_words: list[str] = [s for s in synonyms if s.lower() not in found]

    if found:
        try:
            synonym_page_ids: list[str] = [
                page["id"] for page in found.values()
            ]
            await notion_service.link_synonyms(page_id, synonym_page_ids)
            log.info("Linked synonyms: %s", linked_words)
        except Exception:
            log.exception("Failed to create synonym relations")
            # Return found words as unlinked since linking failed
            return [], list(synonyms)

    if unlinked_words:
        log.info("Unlinked synonyms (not yet in DB): %s", unlinked_words)

    return linked_words, unlinked_words

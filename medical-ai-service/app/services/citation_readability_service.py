from __future__ import annotations

import asyncio
import re
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Message, User
from app.schemas.chat import CitationReadabilityRequest
from app.services.chat_service import (
    get_user_conversation,
    list_messages,
    update_message_metadata,
)
from app.services.citation_access_service import citation_is_accessible

TRANSLATION_UNAVAILABLE = "unavailable"
TRANSLATION_FAILED = "failed"
TRANSLATION_TIMED_OUT = "timed_out"
TRANSLATION_TRANSLATED = "translated"
_ENGLISH_CONTENT = re.compile(r"[A-Za-z]")


def _citation_matches(
    citation: dict[str, Any], locator: CitationReadabilityRequest
) -> bool:
    if locator.document_id is not None and locator.chunk_index is not None:
        return (
            citation.get("document_id") == locator.document_id
            and citation.get("chunk_index") == locator.chunk_index
        )
    return (
        bool(locator.filename and locator.snippet)
        and citation.get("filename") == locator.filename
        and citation.get("snippet") == locator.snippet
    )


def _readability(status: str, snippet_zh: str | None = None) -> dict[str, str]:
    result = {"translation_status": status}
    if snippet_zh:
        result["snippet_zh"] = snippet_zh
    return result


def _find_citation_message(
    messages: list[Message], locator: CitationReadabilityRequest
) -> tuple[Message, int] | None:
    for message in reversed(messages):
        citations = (message.meta or {}).get("citations")
        if message.role != "assistant" or not isinstance(citations, list):
            continue
        for index, citation in enumerate(citations):
            if isinstance(citation, dict) and _citation_matches(citation, locator):
                return message, index
    return None


def get_verified_citation(
    db: Session, user_id: int, conversation_id: int, locator: CitationReadabilityRequest
) -> tuple[Message, int, dict[str, Any]]:
    match = _find_citation_message(list_messages(db, user_id, conversation_id), locator)
    if match is None:
        raise ValueError("Citation not found in this conversation")
    message, index = match
    citation = (message.meta or {}).get("citations", [])[index]
    conversation = get_user_conversation(db, user_id, conversation_id)
    user = db.get(User, user_id)
    if user is None or not citation_is_accessible(db, user, conversation, citation):
        raise ValueError("Citation source is no longer accessible")
    return message, index, citation


def get_protected_citation(
    db: Session, user: User, conversation_id: int, locator: CitationReadabilityRequest
) -> dict[str, Any]:
    from fastapi import HTTPException
    from app.services.citation_access_service import safe_message

    conversation = get_user_conversation(db, user.id, conversation_id)
    for message in reversed(list_messages(db, user.id, conversation_id)):
        if message.role != "assistant":
            continue
        _, metadata = safe_message(db, user, conversation, message)
        citations = (metadata or {}).get("citations", [])
        for citation in citations:
            if isinstance(citation, dict) and _citation_matches(citation, locator):
                return citation
    raise HTTPException(
        status_code=409,
        detail={"code": "EVIDENCE_CHANGED", "message": "引用来源已变化或不可用。"},
    )


async def translate_citation_snippet(
    db: Session,
    user_id: int,
    conversation_id: int,
    locator: CitationReadabilityRequest,
    *,
    llm: Any,
) -> dict[str, str]:
    if locator.document_id is None and not (locator.filename and locator.snippet):
        raise ValueError("A citation locator is required")
    message, index, _ = get_verified_citation(db, user_id, conversation_id, locator)
    metadata = dict(message.meta or {})
    citations = [
        dict(item) if isinstance(item, dict) else item
        for item in metadata.get("citations", [])
    ]
    citation = citations[index]
    snippet = str(citation.get("snippet") or "").strip()
    existing = citation.get("readability")
    if (
        isinstance(existing, dict)
        and existing.get("translation_status") == TRANSLATION_TRANSLATED
    ):
        return _readability(
            TRANSLATION_TRANSLATED, str(existing.get("snippet_zh") or "")
        )
    if not snippet or not _ENGLISH_CONTENT.search(snippet):
        readability = _readability(TRANSLATION_UNAVAILABLE)
    else:
        source = snippet[: settings.CITATION_TRANSLATION_MAX_CHARS]
        try:
            translated = await asyncio.wait_for(
                llm.achat(
                    [
                        {
                            "role": "system",
                            "content": "Translate the supplied English biomedical evidence snippet into concise Chinese. Return only the Chinese translation. Do not add facts, citations, or interpretation.",
                        },
                        {"role": "user", "content": source},
                    ],
                    max_tokens=settings.CITATION_TRANSLATION_MAX_TOKENS,
                ),
                timeout=settings.CITATION_TRANSLATION_TIMEOUT_SECONDS,
            )
            translated = str(translated or "").strip()
            readability = (
                _readability(TRANSLATION_TRANSLATED, translated)
                if translated
                else _readability(TRANSLATION_FAILED)
            )
        except TimeoutError:
            readability = _readability(TRANSLATION_TIMED_OUT)
        except Exception:
            readability = _readability(TRANSLATION_FAILED)

    citation["readability"] = readability
    metadata["citations"] = citations
    update_message_metadata(db, message, metadata)
    return readability

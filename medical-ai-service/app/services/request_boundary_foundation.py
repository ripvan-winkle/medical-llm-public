"""Disabled foundation; no production provider or route calls this service."""

from __future__ import annotations

import hashlib

from app.services.workspace_access import can_access_workspace, permitted_teaching_document
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, cast

from sqlalchemy.orm import Session

from app.common.chat_modes import MEMBER_CHAT_MODE
from app.db.models import Conversation, Document, DocumentChunk, Message, ProtectedAttempt, ResearchWorkspace, User


class BoundaryError(RuntimeError):
    pass


@dataclass(frozen=True)
class RequestedChunk:
    document_id: int
    chunk_id: int
    generation: str
    revision: int
    content_hash: str
    metadata_hash: str | None = None


@dataclass(frozen=True)
class Claim:
    attempt_id: str
    slot_id: str
    user_id: int
    conversation_id: int
    workspace_id: int
    message_ids: tuple[int, ...]
    chunks: tuple[RequestedChunk, ...]
    user_revision: int
    conversation_revision: int
    workspace_revision: int
    assistant_ids: tuple[int, ...] = ()
    history_snapshot: tuple[tuple[int, str, str | None, str | None], ...] = ()
    source_scope_snapshot: tuple | None = None


@dataclass(frozen=True)
class Permit:
    attempt_id: str
    slot_id: str
    messages: tuple[str, ...] = field(repr=False)
    chunks: tuple[str, ...] = field(repr=False)
    payload_hash: str
    executor_id: str
    process_id: str
    started_ns: int
    deadline_ns: int
    message_roles: tuple[str, ...] = ()
    task_hash: str | None = None


def lock_boundary_row(db: Session, model, identifier: int):
    return (db.query(model).filter(model.id == identifier).with_for_update().populate_existing().one_or_none())


def hash_boundary_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _json_hash(value) -> str:
    return hash_boundary_text(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def task_snapshot_hash(request: Claim) -> str | None:
    if request.source_scope_snapshot is None:
        return None
    return _json_hash({
        "scope": request.source_scope_snapshot,
        "chunks": [(item.document_id, item.chunk_id, item.content_hash) for item in request.chunks],
    })


def hash_chunk_location(metadata) -> str:
    metadata = metadata if isinstance(metadata, dict) else {}
    return _json_hash({key: metadata.get(key) for key in ("page_start", "page_end", "section_label")})


def assistant_dependency(db, message, user_id, conversation_id, *, lock=True):
    metadata = message.meta if isinstance(message.meta, dict) else {}
    parent = metadata.get("protected_attempt")
    citations = metadata.get("citations")
    if not isinstance(parent, str) or metadata.get("protected_batch") != "answer" or not isinstance(citations, list):
        raise BoundaryError("history_unavailable")
    attempts = db.query(ProtectedAttempt).filter_by(attempt_id=parent, user_id=user_id, conversation_id=conversation_id)
    key = "p-" + hashlib.sha256((parent + "\0answer").encode()).hexdigest()[:62]
    proofs = db.query(ProtectedAttempt).filter_by(attempt_id=key, state="publication_claimed", user_id=user_id, conversation_id=conversation_id)
    if lock:
        attempts = attempts.with_for_update().populate_existing()
        proofs = proofs.with_for_update().populate_existing()
    attempt, proof = attempts.one_or_none(), proofs.one_or_none()
    published = {"answer": message.content, "citations": citations}
    if "claim_support" in metadata:
        if not isinstance(metadata["claim_support"], list):
            raise BoundaryError("history_unavailable")
        published["claim_support"] = metadata["claim_support"]
    if "answer_structure" in metadata:
        published["answer_structure"] = metadata["answer_structure"]
    payload = json.dumps(published, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if (attempt is None or attempt.state not in {"consumed", "complete"} or not isinstance(attempt.dependencies, dict)
        or proof is None or proof.payload_hash != hash_boundary_text(payload)
        or proof.dependencies != {"parent_attempt_id": parent, "batch_id": "answer"}):
        raise BoundaryError("history_unavailable")
    entry = {"id": message.id, "sha256": hash_boundary_text(message.content), "role": "assistant",
             "metadata_sha256": _json_hash(metadata), "parent": parent,
             "parent_dependencies_sha256": _json_hash(attempt.dependencies)}
    return entry, attempt.dependencies


def validate_message_dependency(db, message, item, user_id, conversation_id):
    if (message is None or message.conversation_id != conversation_id or not message.content
        or hash_boundary_text(message.content) != item.get("sha256")):
        raise BoundaryError("history_unavailable")
    if item.get("role", "user") == "user" and message.role == "user":
        return
    if item.get("role") != "assistant" or message.role != "assistant":
        raise BoundaryError("history_unavailable")
    expected, _ = assistant_dependency(db, message, user_id, conversation_id)
    if expected != item:
        raise BoundaryError("history_unavailable")


def claim_once(db: Session, request: Claim, *, slot_owned: Callable[[str], bool],
               executor_id: str | None = None, process_id: str | None = None,
               monotonic_ns: Callable[[], int] | None = None, max_claim_delay_ns: int | None = None) -> Permit:
    """Return a permit only after confirmed commit; callers must supply a real slot guard."""
    if (db.in_transaction() or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request.attempt_id)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request.slot_id)
        or any(type(x) is not int or x <= 0 for x in (request.user_id, request.conversation_id, request.workspace_id))
        or any(type(x) is not int or x <= 0 for x in (request.user_revision, request.conversation_revision, request.workspace_revision))
        or not request.message_ids or len(set(request.message_ids)) != len(request.message_ids)
        or len(set(request.assistant_ids)) != len(request.assistant_ids)
        or len(request.assistant_ids) > 10
        or any(type(x) is not int or x <= 0 for x in (*request.message_ids, *request.assistant_ids))
        or set(request.message_ids) & set(request.assistant_ids)
        or len({(x.document_id, x.chunk_id) for x in request.chunks}) != len(request.chunks)
        or not isinstance(executor_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", executor_id)
        or not isinstance(process_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", process_id)
        or monotonic_ns is None or type(max_claim_delay_ns) is not int or not 0 < max_claim_delay_ns < 45_000_000_000):
        raise BoundaryError("invalid_request")
    try:
        if slot_owned(request.slot_id) is not True:
            raise BoundaryError("execution_slot_unavailable")
        user = lock_boundary_row(db, User, request.user_id)
        conversation = lock_boundary_row(db, Conversation, request.conversation_id)
        workspace = lock_boundary_row(db, ResearchWorkspace, request.workspace_id)
        if (user is None or not user.is_active or user.is_guest or conversation is None
            or conversation.user_id != user.id or conversation.deleted_at is not None
            or conversation.mode == MEMBER_CHAT_MODE
            or conversation.workspace_id != request.workspace_id or workspace is None
            or workspace.status != "active" or not workspace.collection
            or user.authorization_revision != request.user_revision
            or conversation.authorization_revision != request.conversation_revision
            or workspace.authorization_revision != request.workspace_revision
            or not can_access_workspace(user, workspace)):
            raise BoundaryError("access_changed")
        if request.source_scope_snapshot is not None:
            revision, entries, expected_scope, active_ids = request.source_scope_snapshot
            actual = conversation.source_scope
            expected = [{'id': item[0], 'generation': item[1], 'revision': item[2]} for item in entries]
            if (conversation.source_scope_revision != revision or actual != expected_scope
                or (expected_scope is not None and expected_scope.get('documents') != expected)
                or (entries and not set(item.document_id for item in request.chunks).issubset(set(active_ids)))):
                raise BoundaryError('evidence_changed')
            for identifier, generation, doc_revision in entries:
                doc = lock_boundary_row(db, Document, identifier)
                if (doc is None or doc.collection != workspace.collection or doc.evidence_mutating
                    or doc.status not in {'indexed', 'ready'} or doc.source_generation != generation
                    or doc.authorization_revision != doc_revision
                    or not permitted_teaching_document(db, user, doc)
                    or not (doc.owner_user_id == user.id or (doc.visibility == 'team' and doc.team_value == user.team_value))):
                    raise BoundaryError('evidence_changed')
        documents: dict[int, dict[str, Any]] = {x.document_id: {"id": x.document_id, "generation": x.generation, "revision": x.revision} for x in request.chunks}
        chunk_deps: dict[int, dict[str, Any]] = {x.chunk_id: {"id": x.chunk_id, "document_id": x.document_id, "sha256": x.content_hash, **({"location_sha256": x.metadata_hash} if x.metadata_hash is not None else {})} for x in request.chunks}
        message_deps: dict[int, dict[str, Any]] = {}
        for identifier in request.assistant_ids:
            assistant = db.get(Message, identifier)
            if assistant is None or assistant.role != "assistant" or assistant.conversation_id != conversation.id:
                raise BoundaryError("history_unavailable")
            entry, inherited = assistant_dependency(db, assistant, user.id, conversation.id, lock=False)
            for key, expected in (("user_revision", user.authorization_revision), ("conversation_revision", conversation.authorization_revision), ("workspace_revision", workspace.authorization_revision)):
                if inherited.get(key) != expected:
                    raise BoundaryError("access_changed")
            for key, target in (("documents", documents), ("chunks", chunk_deps), ("messages", message_deps)):
                items = inherited.get(key)
                if not isinstance(items, list) or len(items) > 4096:
                    raise BoundaryError("dependencies_unavailable")
                for item in items:
                    if not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] <= 0:
                        raise BoundaryError("dependencies_unavailable")
                    if item["id"] in target and target[item["id"]] != item:
                        existing = target[item["id"]]
                        if key != "chunks" or any(existing.get(k) != item.get(k) for k in ("id", "document_id", "sha256")) or (existing.get("location_sha256") and item.get("location_sha256") and existing["location_sha256"] != item["location_sha256"]):
                            raise BoundaryError("evidence_changed")
                        target[item["id"]] = existing if existing.get("location_sha256") else item
                    else:
                        target[item["id"]] = item
            if identifier in message_deps and message_deps[identifier] != entry:
                raise BoundaryError("history_unavailable")
            message_deps[identifier] = entry
        if any(len(items) > 4096 for items in (documents, chunk_deps, message_deps)):
            raise BoundaryError("dependencies_unavailable")
        docs = {}
        for identifier in sorted(documents):
            document = lock_boundary_row(db, Document, identifier)
            if (document is None or document.evidence_mutating or document.status not in {"indexed", "ready"}
                or document.collection != workspace.collection or not document.source_generation
                or document.source_generation != documents[identifier].get("generation")
                or document.authorization_revision != documents[identifier].get("revision")
                or not permitted_teaching_document(db, user, document)
                or not (document.owner_user_id == user.id
                        or (document.visibility == "team" and document.team_value == user.team_value))):
                raise BoundaryError("evidence_changed")
            docs[identifier] = document
        messages = {}
        for identifier in sorted(set(request.message_ids) | set(message_deps)):
            message = lock_boundary_row(db, Message, identifier)
            if identifier in request.message_ids and (message is None or message.role != "user"):
                raise BoundaryError("history_unavailable")
            if identifier not in message_deps:
                if message is None or message.role != "user" or not message.content:
                    raise BoundaryError("history_unavailable")
                message_deps[identifier] = {"id": identifier, "sha256": hash_boundary_text(message.content)}
            validate_message_dependency(db, message, message_deps[identifier], user.id, conversation.id)
            messages[identifier] = message.content
        if request.history_snapshot:
            selected = set(request.message_ids) | set(request.assistant_ids)
            if {item[0] for item in request.history_snapshot} != selected or len(request.history_snapshot) != len(selected):
                raise BoundaryError("history_unavailable")
            for identifier, content_hash, metadata_hash, dependencies_hash in request.history_snapshot:
                item = message_deps[identifier]
                if (item.get("sha256") != content_hash
                    or item.get("metadata_sha256") != metadata_hash
                    or item.get("parent_dependencies_sha256") != dependencies_hash):
                    raise BoundaryError("history_unavailable")
        chunks = {}
        for identifier, item in sorted(chunk_deps.items()):
            document = docs.get(cast(int, item.get("document_id")))
            if document is None:
                raise BoundaryError("evidence_changed")
            try:
                canonical = str(uuid.UUID(document.source_generation)) == document.source_generation
            except (TypeError, ValueError, AttributeError):
                canonical = False
            chunk = lock_boundary_row(db, DocumentChunk, identifier)
            if (not canonical or chunk is None or chunk.document_id != document.id
                or hash_boundary_text(chunk.content) != item.get("sha256")
                or ("location_sha256" in item and hash_chunk_location(chunk.meta) != item["location_sha256"])):
                raise BoundaryError("evidence_changed")
            chunks[(document.id, identifier)] = chunk.content
        selected_messages = sorted((*request.message_ids, *request.assistant_ids))
        roles = tuple("assistant" if x in request.assistant_ids else "user" for x in selected_messages)
        payload: dict[str, list[str] | str] = {
            "messages": [messages[x] for x in selected_messages],
            "chunks": [chunks[(x.document_id, x.chunk_id)] for x in request.chunks],
        }
        if request.assistant_ids:
            payload["roles"] = list(roles)
        task_hash = task_snapshot_hash(request)
        if task_hash is not None:
            payload["task_hash"] = task_hash
        deps = {"user_revision": user.authorization_revision, "conversation_revision": conversation.authorization_revision,
                "workspace_revision": workspace.authorization_revision,
                "documents": list(documents.values()), "messages": list(message_deps.values()),
                "chunks": list(chunk_deps.values())}
        started_ns = monotonic_ns()
        if type(started_ns) is not int or started_ns < 0:
            raise BoundaryError("clock_unavailable")
        deadline_ns = started_ns + max_claim_delay_ns
        payload_hash = hash_boundary_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        db.add(ProtectedAttempt(attempt_id=request.attempt_id, user_id=user.id, conversation_id=conversation.id,
                                workspace_id=workspace.id, slot_id=request.slot_id, state="claimed",
                                executor_id=executor_id, process_id=process_id, started_ns=started_ns,
                                deadline_ns=deadline_ns, payload_hash=payload_hash, dependencies=deps))
        db.flush()
        if slot_owned(request.slot_id) is not True:
            raise BoundaryError("execution_slot_unavailable")
    except Exception:
        db.rollback()
        raise
    try:
        db.commit()
    except Exception:
        # A failed acknowledgment cannot prove whether the server committed.
        raise BoundaryError("commit_unknown") from None
    return Permit(request.attempt_id, request.slot_id, tuple(payload["messages"]), tuple(payload["chunks"]),
                  payload_hash, executor_id, process_id, started_ns, deadline_ns, roles if request.assistant_ids else (), task_hash)


def consume_and_invoke(db: Session, permit: Permit, *, executor_id: str, process_id: str,
                       monotonic_ns: Callable[[], int], slot_owned: Callable[[str], bool],
                       invoke: Callable[[Permit], object]) -> object:
    """Persist one consumption and check the short boundary before the injected call."""
    if db.in_transaction() or executor_id != permit.executor_id or process_id != permit.process_id:
        raise BoundaryError("attempt_unavailable")
    last_ns = permit.started_ns
    def current() -> int:
        nonlocal last_ns
        try:
            if slot_owned(permit.slot_id) is not True:
                raise BoundaryError("permit_expired")
            now = monotonic_ns()
            if type(now) is not int or now < last_ns or now >= permit.deadline_ns:
                raise BoundaryError("permit_expired")
            last_ns = now
            return now
        except BoundaryError:
            raise
        except Exception:
            raise BoundaryError("permit_expired") from None
    payload: dict[str, list[str] | str] = {
        "messages": list(permit.messages),
        "chunks": list(permit.chunks),
    }
    if permit.message_roles:
        payload["roles"] = list(permit.message_roles)
    if permit.task_hash is not None:
        payload["task_hash"] = permit.task_hash
    if hash_boundary_text(json.dumps(payload, ensure_ascii=False, sort_keys=True)) != permit.payload_hash:
        raise BoundaryError("snapshot_changed")
    try:
        current()
        row = (db.query(ProtectedAttempt).filter_by(attempt_id=permit.attempt_id)
               .with_for_update().populate_existing().one_or_none())
        if (row is None or row.state != "claimed" or row.slot_id != permit.slot_id
            or row.executor_id != executor_id or row.process_id != process_id or row.payload_hash != permit.payload_hash
            or row.started_ns != permit.started_ns or row.deadline_ns != permit.deadline_ns):
            raise BoundaryError("attempt_unavailable")
        row.state = "consumed"
        db.flush()
        current()
    except Exception:
        db.rollback()
        raise
    try:
        db.commit()
    except Exception:
        raise BoundaryError("commit_unknown") from None
    current()
    return invoke(permit)


def settle_once(db: Session, attempt_id: str, slot_id: str, outcome: str) -> None:
    if db.in_transaction() or outcome not in {"complete", "failed", "cancelled", "unknown"}:
        raise BoundaryError("invalid_settlement")
    try:
        row = (db.query(ProtectedAttempt).filter_by(attempt_id=attempt_id)
               .with_for_update().populate_existing().one_or_none())
        if row is None or row.slot_id != slot_id or row.state != "consumed":
            raise BoundaryError("attempt_unavailable")
        row.state = outcome
        db.flush()
    except Exception:
        db.rollback()
        raise
    try:
        db.commit()
    except Exception:
        raise BoundaryError("commit_unknown") from None

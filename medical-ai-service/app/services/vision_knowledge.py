"""Run isolated Vision turns using the protected RAG boundary."""

from __future__ import annotations

import hmac
import re
from dataclasses import dataclass, replace
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentChunk, ResearchWorkspace, User
from app.db.models.vision_knowledge import VisionKnowledgeTurn
from app.schemas.chat import ChatRequest
from app.services import protected_rag_runtime as runtime
from app.services.protected_rag_candidates import scoped_local_candidates
from app.services.request_boundary_foundation import RequestedChunk, hash_boundary_text, hash_chunk_location
from app.services.vision_knowledge_answer import (
    AnswerPart, Intent, VisionAnswerProfile, approved_passages, question_intent, teaching_sentences,
)
from app.services.vision_knowledge_security import digest
from app.services.vision_pilot_receipt import canonical, exact, failure
from app.services.vision_trial_questions import (
    NO_SYMPTOM_EVIDENCE, NO_TEACHING_EVIDENCE, TeachingFact, TrialQuestion, teaching_question,
)

_LOOKUP = re.compile(r"第([一二三四五1-5])项")
_ORDINALS = dict(zip("一二三四五12345", (1, 2, 3, 4, 5) * 2, strict=True))
_NHLBI_ANATOMY_SOURCE = (
    "E3-teaching-excerpt-r1.pdf", "r1", "What is pleural effusion?",
    "https://www.nhlbi.nih.gov/health/pleural-disorders/types",
    "b4945fd92faaac8edd8b4ad65c4b59e3210f985b3dc543a6e3518e7417dedb13",
)


@dataclass(frozen=True)
class Material:
    filename: str
    label: str
    topic: str
    title: str
    edition: str
    section: str
    url: str
    page: int
    chunk_index: int
    chunk_hash: str
    excerpt_hash: str
    authors: str | None = None
    license_url: str | None = None
    upstream_version: str | None = None
    definition_ids: tuple[int, ...] = ()
    sign_ids: tuple[int, ...] = ()
    symptom_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class SelectedSource:
    document_id: int
    vector_id: str
    pin: RequestedChunk
    material: Material
    sentence_ids: tuple[int, ...]
    projection: str | None = None


def select_source(item, intent: Intent, prior_sentence_id: int | None = None,
                  *, fact: TeachingFact | None = None) -> SelectedSource:
    doc, chunk, pin, material, excerpt = item
    sentences = teaching_sentences(chunk.content)
    available = range(1, len(sentences) + 1)
    ids: tuple[int, ...]
    if intent == Intent.SOURCE:
        if type(prior_sentence_id) is not int or prior_sentence_id not in available:
            raise failure(409, "INVALID_PARENT")
        ids = (prior_sentence_id,)
    elif intent == Intent.DEFINITION:
        ids = material.definition_ids
    elif intent == Intent.ANATOMY:
        locator = (material.filename, material.edition, material.section, material.url, digest(excerpt.encode()))
        # E3's frozen publisher excerpt names the space. Its approved Chinese guide locates it.
        ids = tuple(available) if fact is not None and locator == _NHLBI_ANATOMY_SOURCE else ()
    elif intent == Intent.SIZE:
        strict_threshold = material.label == "E5" and material.edition == "r3" and "measuring >3 cm" in excerpt
        ids = material.definition_ids if strict_threshold else ()
    elif intent == Intent.SIGN:
        ids = material.sign_ids
    elif intent == Intent.SYMPTOM:
        ids = material.symptom_ids
    else:
        ids = tuple(available)
    if any(identifier not in available for identifier in ids):
        raise failure(409, "EVIDENCE_CHANGED")
    if fact is not None:
        ids = tuple(identifier for identifier in ids
                    if material.label == fact.label and fact.supported_by(sentences[identifier - 1]))
    return SelectedSource(doc.id, chunk.vector_id, pin, material, ids, fact.projection if fact and ids else None)


class VisionKnowledge:
    def __init__(self, sessions, workspace_id, materials, rag_service, approved_questions, generation_window=None,
                 *, teaching_trial=False):
        self.sessions = sessions
        self.workspace_id = workspace_id
        self.materials = {row.filename: row for row in materials}
        self.rag_service = rag_service
        self.approved_questions = frozenset(approved_questions)
        self.generation_window = generation_window
        self.teaching_trial = teaching_trial
        self.teaching_topics = {row.label: row.topic for row in self.materials.values()} if teaching_trial else {}

    def workspace(self, db):
        ws = db.get(ResearchWorkspace, self.workspace_id)
        owner = db.get(User, ws.owner_user_id) if ws and ws.owner_user_id else None
        if not ws or ws.status != "active" or ws.is_sample or not owner or (
            not owner.is_active or owner.is_guest or owner.role != "user"
        ):
            raise failure(403, "ACCESS_CHANGED")
        return ws, owner

    def get_turn(self, db, ws, owner, operation, identity):
        row = db.get(VisionKnowledgeTurn, operation)
        if row is None or row.workspace_id != ws.id or not hmac.compare_digest(row.identity_sha256, identity):
            raise failure(404, "OPERATION_NOT_FOUND")
        if (row.workspace_revision, row.owner_revision) != (ws.authorization_revision, owner.authorization_revision):
            raise failure(403, "ACCESS_CHANGED")
        return row

    def source(self, db, ws, owner, doc_id, chunk_index):
        doc = db.get(Document, doc_id)
        if not doc or doc.filename not in self.materials or (
            doc.owner_user_id != owner.id or doc.collection != ws.collection or doc.visibility != "private"
            or doc.status not in ("indexed", "ready") or doc.evidence_mutating or not doc.source_generation
        ):
            raise failure(409, "EVIDENCE_CHANGED")
        material = self.materials[doc.filename]
        if chunk_index != material.chunk_index:
            raise failure(409, "EVIDENCE_CHANGED")
        chunk = db.query(DocumentChunk).filter_by(document_id=doc.id, chunk_index=chunk_index).one_or_none()
        if chunk is None or hash_boundary_text(chunk.content) != material.chunk_hash:
            raise failure(409, "EVIDENCE_CHANGED")
        excerpt, _ = approved_passages(chunk.content)
        if digest(excerpt.encode()) != material.excerpt_hash:
            raise failure(409, "EVIDENCE_CHANGED")
        pin = RequestedChunk(doc.id, chunk.id, doc.source_generation, doc.authorization_revision,
                             material.chunk_hash, hash_chunk_location(chunk.meta))
        return doc, chunk, pin, material, excerpt

    def available_sources(self, db, ws, owner):
        docs = db.query(Document).filter(
            Document.filename.in_(self.materials),
            Document.owner_user_id == owner.id, Document.collection == ws.collection,
            Document.visibility == "private", Document.evidence_mutating.is_(False),
            Document.status.in_(("ready", "indexed")),
        )
        result = {}
        names = set()
        for doc in docs:
            if doc.filename in names:
                raise failure(409, "EVIDENCE_CHANGED")
            names.add(doc.filename)
            item = self.source(db, ws, owner, doc.id, self.materials[doc.filename].chunk_index)
            result[item[1].vector_id] = item
        return result

    def receipt(self, db, ws, owner, turn, *, include_excerpts=False, include_selections=False):
        result = dict(
            operation_id=turn.operation_id, parent_operation_id=turn.request_payload.get("parent_operation_id"),
            state="unknown", retrieval_status=turn.retrieval_status or "pending",
            retrieval_run_id=turn.retrieval_run_id,
            retrieval_executed=turn.retrieval_source == "milvus", retrieval_source=turn.retrieval_source,
            provider_admissions=turn.provider_admissions, response=None, citations=[],
        )
        if turn.local_error:
            if turn.local_error == "PROVIDER_OUTCOME_UNKNOWN":
                result.update(error_code=turn.local_error)
            else:
                result.update(state="failed", error_code=turn.local_error)
            return result
        if turn.retrieval_status == "no_hit":
            if self.teaching_trial and result["parent_operation_id"]:
                self.parent_receipt(db, ws, owner, turn.identity_sha256, result["parent_operation_id"])
            result.update(state="complete", response=turn.request_payload.get("trial_no_evidence")
                          or "当前授权教学资料中没有找到相关内容。")
            return result
        proxy = SimpleNamespace(
            operation_id=turn.operation_id, body_sha256=turn.request_sha256,
            vision_body_sha256=turn.identity_sha256, local_error=None,
            native_operation_id=turn.native_operation_id, payload={"message": turn.request_payload["question"]},
        )
        allowed = {item[0].id for item in self.available_sources(db, ws, owner).values()}
        proof = exact(db, ws, proxy, allowed_ids=allowed, include_sentence_ids=include_selections)
        if proof["state"] != "running":
            result["state"] = proof["state"]
        if not proof["exact"]:
            return result
        if result["parent_operation_id"]:
            self.parent_receipt(db, ws, owner, turn.identity_sha256, result["parent_operation_id"])
        checked = []
        for ref in proof["citations"]:
            doc, _, _, material, excerpt = self.source(db, ws, owner, ref["document_id"], ref["chunk_index"])
            if (ref["source_generation"], ref["source_revision"]) != (
                doc.source_generation, doc.authorization_revision
            ):
                raise failure(409, "EVIDENCE_CHANGED")
            item = {
                "label": material.label, "title": material.title, "filename": material.filename,
                "edition": material.edition, "page_start": material.page, "page_end": material.page,
                "section": material.section, "source_url": material.url, "chunk_index": material.chunk_index,
                "authors": material.authors, "license_url": material.license_url,
                "upstream_version": material.upstream_version,
                "source_generation": doc.source_generation, "source_revision": doc.authorization_revision,
                "excerpt_sha256": material.excerpt_hash,
            }
            item["citation_id"] = digest(canonical([turn.operation_id, item]))
            if include_excerpts:
                item["excerpt"] = excerpt
            if include_selections:
                item["selected_sentence_id"] = ref["selected_sentence_id"]
            checked.append(item)
        if not checked:
            raise failure(409, "EVIDENCE_CHANGED")
        result.update(response=proof["response"], citations=checked, answer_sha256=proof["answer_sha256"])
        return result

    def parent_receipt(self, db, ws, owner, identity, parent_id, *, include_selections=False):
        parent = self.get_turn(db, ws, owner, parent_id, identity)
        proof = self.receipt(db, ws, owner, parent, include_selections=include_selections)
        approved = (parent.request_payload.get("teaching_trial") is True if self.teaching_trial else
                    parent.request_payload["question"] in self.approved_questions)
        if proof["state"] != "complete" or not proof["citations"] or not approved:
            raise failure(409, "INVALID_PARENT")
        return parent, proof

    def select_parent_sources(self, db, ws, owner, identity, payload, intent, checked_parent=None, *, fact=None,
                              source_facet=None):
        parent, receipt = checked_parent or self.parent_receipt(
            db, ws, owner, identity, payload["parent_operation_id"], include_selections=intent == Intent.SOURCE,
        )
        refs = receipt["citations"]
        ordinal = _LOOKUP.search(payload["question"])
        if ordinal:
            index = _ORDINALS[ordinal[1]]
            if index > len(refs):
                raise failure(409, "INVALID_PARENT")
            refs = [refs[index - 1]]
        by_filename = {item[3].filename: item for item in self.available_sources(db, ws, owner).values()}
        selected = []
        for ref in refs:
            if self.teaching_trial and ref["label"] not in payload["labels"]:
                continue
            item = by_filename.get(ref["filename"])
            if not item or (item[0].source_generation, item[0].authorization_revision, item[1].chunk_index,
                            item[3].url, item[3].section, item[3].edition, item[3].page) != (
                ref["source_generation"], ref["source_revision"], ref["chunk_index"],
                ref["source_url"], ref["section"], ref["edition"], ref["page_start"]
            ):
                raise failure(409, "EVIDENCE_CHANGED")
            if source_facet == Intent.SYMPTOM and ref["selected_sentence_id"] not in item[3].symptom_ids:
                continue
            selected.append(select_source(item, intent, ref.get("selected_sentence_id"), fact=fact))
        return parent.request_payload["question"], selected

    @staticmethod
    async def select_trial_sources(service, plan: TrialQuestion, sources, scope) -> tuple[list[SelectedSource], bool]:
        options = {key: item for key, item in sources.items() if not plan.labels or item[3].label in plan.labels}
        if plan.intent not in (Intent.GENERAL, Intent.ANATOMY):
            options = {key: item for key, item in options.items() if select_source(item, plan.intent).sentence_ids}
        if not options or not plan.local_query:
            return [], False
        # The actual deidentified question is transient and only enters the local retriever.
        hits = await scoped_local_candidates(service, plan.local_query, vector_ids=tuple(options), **scope)
        if plan.intent == Intent.GENERAL:
            return [], True
        selected = [
            select_source(options[hit.vector_id], plan.intent, fact=plan.fact)
            for hit in hits if hit.vector_id in options
        ]
        by_label = {item.material.label: item for item in selected if item.sentence_ids}
        return ([by_label[label] for label in plan.labels] if all(label in by_label for label in plan.labels) else []), True

    async def select_compound(self, service, plan: TrialQuestion, sources, scope):
        selected: dict[str, SelectedSource] = {}
        positions: dict[str, int] = {}
        supported = []
        gaps = []
        searched = False
        for part in plan.parts:
            if part.no_evidence or part.intent in (Intent.GENERAL, Intent.SOURCE):
                gaps.append(AnswerPart(part.no_evidence or NO_TEACHING_EVIDENCE))
                continue
            matches, executed = await self.select_trial_sources(service, part, sources, scope)
            searched |= executed
            # One pinned source can serve several parts only when the same sentence supports each.
            compatible = [
                replace(item, sentence_ids=tuple(
                    identifier for identifier in item.sentence_ids if identifier in selected[item.vector_id].sentence_ids
                )) if item.vector_id in selected else item
                for item in matches
            ]
            if not compatible or any(not item.sentence_ids for item in compatible):
                gaps.append(AnswerPart(NO_SYMPTOM_EVIDENCE if part.intent == Intent.SYMPTOM else NO_TEACHING_EVIDENCE))
                continue
            for item in compatible:
                if item.vector_id not in positions:
                    positions[item.vector_id] = len(positions) + 1
                selected[item.vector_id] = item
            supported.append(AnswerPart(part.question, tuple(positions[item.vector_id] for item in compatible)))
        return list(selected.values()), tuple(supported + gaps), searched

    async def submit(self, operation, identity, request_sha, payload, reauthorize):
        with self.sessions() as db:
            ws, owner = self.workspace(db)
            old = db.get(VisionKnowledgeTurn, operation)
            if old is not None:
                return self.replay(db, ws, owner, operation, identity, request_sha)
            checked_parent = None
            no_evidence = None
            plan = None
            if self.teaching_trial:
                if payload["parent_operation_id"]:
                    checked_parent = self.parent_receipt(db, ws, owner, identity, payload["parent_operation_id"],
                                                         include_selections=True)
                inherited = tuple(ref["label"] for ref in checked_parent[1]["citations"]) if checked_parent else ()
                plan = teaching_question(payload["question"], topics=self.teaching_topics,
                                         requested=tuple(payload["labels"]), inherited=inherited)
                intent, no_evidence = plan.intent, plan.no_evidence
                payload = {**payload, "question": plan.question, "labels": list(plan.labels), "teaching_trial": True}
                if no_evidence or intent == Intent.SYMPTOM:
                    payload["trial_no_evidence"] = no_evidence or NO_SYMPTOM_EVIDENCE
            else:
                if payload["question"] not in self.approved_questions:
                    raise failure(422, "QUESTION_NOT_APPROVED")
                intent = question_intent(payload["question"])
            parent_question = None
            parent_sources = None
            if payload["parent_operation_id"] and not no_evidence:
                parent_question, parent_sources = self.select_parent_sources(
                    db, ws, owner, identity, payload, intent, checked_parent=checked_parent,
                    fact=plan.fact if plan else None, source_facet=plan.source_facet if plan else None,
                )
                if plan and plan.source_facet and not parent_sources:
                    no_evidence = "上一轮没有已发布、可回查的症状出处。"
                    payload["trial_no_evidence"] = no_evidence
            elif intent == Intent.SOURCE or _LOOKUP.search(payload["question"]):
                raise failure(409, "INVALID_PARENT")
            row = VisionKnowledgeTurn(
                operation_id=operation, workspace_id=ws.id, identity_sha256=identity,
                request_sha256=request_sha, request_payload=payload,
                owner_revision=owner.authorization_revision, workspace_revision=ws.authorization_revision,
            )
            if no_evidence:
                row.retrieval_run_id = str(uuid4())
                row.retrieval_source = "parent_recheck" if checked_parent else "empty_scope"
                row.retrieval_status = "no_hit"
            db.add(row)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                return self.replay(db, ws, owner, operation, identity, request_sha)
            if no_evidence:
                if reauthorize() != identity:
                    raise failure(403, "ACCESS_CHANGED")
                return self.read(operation, identity)
            try:
                context = runtime.prepare(ChatRequest(
                    message=payload["question"], workspace_key=ws.key, operation_id=operation), owner, db)
                row.native_operation_id = context.operation_id
                db.commit()
            except HTTPException as exc:
                self.record_error(operation, exc)
                raise

        def check_authorization(db: Session) -> None:
            ws, owner = self.workspace(db)
            self.get_turn(db, ws, owner, operation, identity)
            if parent_sources is not None:
                self.parent_receipt(db, ws, owner, identity, payload["parent_operation_id"])

        def guard(db: Session | None = None) -> None:
            if reauthorize() != identity:
                raise failure(403, "ACCESS_CHANGED")
            if db is not None:
                # Publication already holds the owner and source row locks.
                check_authorization(db)
            else:
                with self.sessions() as session:
                    check_authorization(session)

        def record_admission(labels):
            with self.sessions.begin() as db:
                if self.generation_window is not None:
                    self.generation_window(db, self.workspace_id, payload, labels)
                row = db.get(VisionKnowledgeTurn, operation, with_for_update=True)
                if not row or row.provider_admissions:
                    raise failure(409, "OPERATION_ALREADY_CLAIMED")
                row.provider_admissions = 1

        async def retrieve(service, question, **scope):
            parts = ()
            locations = ()
            if parent_sources is not None:
                selected = parent_sources
                retrieval_source = "parent_recheck"
                if plan and intent == Intent.SOURCE:
                    locations = tuple(
                        (item.material.title, item.material.section, item.material.page, item.material.authors)
                        for item in selected
                    )
            else:
                with self.sessions() as db:
                    ws, owner = self.workspace(db)
                    options = self.available_sources(db, ws, owner)
                if plan:
                    if plan.parts:
                        selected, parts, searched = await self.select_compound(service, plan, options, scope)
                    else:
                        selected, searched = await self.select_trial_sources(service, plan, options, scope)
                    retrieval_source = "milvus" if searched else "empty_scope"
                else:
                    hits = await scoped_local_candidates(service, question, vector_ids=tuple(options), **scope) if options else []
                    selected = [select_source(options[hit.vector_id], intent) for hit in hits if hit.vector_id in options]
                    mentioned = sorted((question.find(item[3].topic), item[3].label) for item in options.values()
                                       if item[3].topic in question)
                    if mentioned:
                        by_label = {item.material.label: item for item in selected}
                        selected = [by_label[label] for _, label in mentioned] if all(
                            label in by_label for _, label in mentioned
                        ) else []
                    retrieval_source = "milvus" if options else "empty_scope"
            if any(not item.sentence_ids for item in selected):
                selected = []
            context.pinned_chunks = tuple(item.pin for item in selected)
            context.isolated_answer_profile = VisionAnswerProfile(
                tuple(item.material.chunk_hash for item in selected),
                lambda: record_admission(tuple(item.material.label for item in selected)),
                parent_question, tuple(item.sentence_ids for item in selected), parts=parts, source_locations=locations,
                projections=tuple(item.projection for item in selected),
            )
            with self.sessions.begin() as db:
                row = db.get(VisionKnowledgeTurn, operation)
                row.retrieval_run_id = str(uuid4())
                row.retrieval_source = retrieval_source
                row.retrieval_status = "hit" if selected else "pending"
                if parts and not selected:
                    row.request_payload = {**row.request_payload, "trial_no_evidence": "\n\n".join(
                        dict.fromkeys(part.text for part in parts)
                    )}
            return [SimpleNamespace(document_id=item.document_id, vector_id=item.vector_id) for item in selected]

        context.candidate_provider = retrieve
        context.authorization_guard = guard
        context.publication_guard = guard
        context.isolated_answer_profile = VisionAnswerProfile((), lambda: record_admission(()))
        try:
            await runtime.sync_answer(context, self.rag_service)
        except HTTPException as exc:
            if not self.record_error(operation, exc):
                raise
        guard()
        return self.read(operation, identity)

    def record_error(self, operation, exc):
        code = exc.detail.get("code") if isinstance(exc.detail, dict) else None
        with self.sessions.begin() as db:
            row = db.get(VisionKnowledgeTurn, operation)
            if code in {"NO_MATCH", "NO_DOCUMENTS"} and not row.provider_admissions and row.retrieval_status == "pending":
                row.retrieval_status = "no_hit"
                return True
            row.local_error = code or "UPSTREAM_UNAVAILABLE"
        return False

    def replay(self, db, ws, owner, operation, identity, request_sha):
        old = self.get_turn(db, ws, owner, operation, identity)
        if not hmac.compare_digest(old.request_sha256, request_sha):
            raise failure(409, "OPERATION_BODY_CHANGED")
        return self.receipt(db, ws, owner, old)

    def read(self, operation, identity, citation=None):
        with self.sessions() as db:
            ws, owner = self.workspace(db)
            row = self.get_turn(db, ws, owner, operation, identity)
            result = self.receipt(db, ws, owner, row, include_excerpts=citation is not None)
            if citation is None:
                return result
            for ref in result["citations"]:
                if hmac.compare_digest(ref["citation_id"], citation):
                    return {"operation_id": operation, **ref}
        raise failure(404, "CITATION_NOT_FOUND")

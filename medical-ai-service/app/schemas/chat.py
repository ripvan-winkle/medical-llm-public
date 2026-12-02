from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.chat_modes import EVIDENCE_CHAT_MODE


class ConversationHistoryMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    conversation_id: int | None = None
    conversation_history: list[ConversationHistoryMessage] | None = None
    collection: str | None = Field(default=None, max_length=128)
    workspace_key: str | None = Field(default=None, max_length=128)
    source_document_ids: list[Annotated[int, Field(gt=0, strict=True)]] | None = Field(default=None, max_length=10)
    operation_id: str | None = Field(default=None, min_length=1, max_length=64)
    multi_doc_mode: bool = False

    @field_validator("collection", "workspace_key")
    @classmethod
    def normalize_collection(cls, value: str | None) -> str | None:
        normalized = (value or "").strip()
        return normalized or None

    @field_validator("source_document_ids")
    @classmethod
    def normalize_document_ids(cls, values: list[int] | None) -> list[int] | None:
        if values and len(set(values)) != len(values):
            raise ValueError("document IDs must be unique")
        return sorted(values) if values else None

    def history_dicts(self) -> list[dict[str, str]] | None:
        if not self.conversation_history:
            return None
        return [item.model_dump() for item in self.conversation_history]


class MemberChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1)
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    conversation_id: int | None = Field(default=None, gt=0, strict=True)
    retry_attempt_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    answer_mode: Literal["auto", "ordinary"] | None = None

    @field_validator("message")
    @classmethod
    def reject_blank_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message cannot be blank")
        return value


class RAGCitationRead(BaseModel):
    content: str
    filename: str | None = None
    document_id: int | None = None
    chunk_index: int | None = None
    vector_id: str | None = None
    score: float | None = None
    rerank_score: float | None = None
    metadata: dict[str, Any] | None = None
    # V2.3 新增：最相关片段与匹配度
    snippet: str | None = None
    match_score: float | None = None
    page_start: int | None = None
    page_end: int | None = None
    section_label: str | None = None


class CitationReadabilityRequest(BaseModel):
    document_id: int | None = None
    chunk_index: int | None = None
    filename: str | None = Field(default=None, max_length=512)
    snippet: str | None = Field(default=None, max_length=480)

    @field_validator("filename", "snippet")
    @classmethod
    def normalize_readability_locator(cls, value: str | None) -> str | None:
        normalized = (value or "").strip()
        return normalized or None


class CitationReadabilityRead(BaseModel):
    snippet_zh: str | None = None
    translation_status: str


class KGEntityRead(BaseModel):
    name: str
    type: str


class KGCitationRead(BaseModel):
    head: str
    rel: str
    tail: str
    source: str


class EvidenceMatrixEntryRead(BaseModel):
    dimension: str
    papers: list[str] = Field(default_factory=list)
    consensus_label: str | None = None
    entries: list[dict[str, Any]] = Field(default_factory=list)


class EvidenceMatrixRead(BaseModel):
    entries: list[EvidenceMatrixEntryRead] = Field(default_factory=list)
    papers_covered: list[str] = Field(default_factory=list)
    degraded: bool = False
    degraded_reason: str | None = None


class ClaimSupportRead(BaseModel):
    claim_id: str
    text: str
    citation_indexes: list[int] = Field(default_factory=list)
    support: str = "unknown"


class RetrievalSummaryRead(BaseModel):
    scope: str | None = None
    candidate_count: int | None = Field(default=None, ge=0)
    reranked_count: int | None = Field(default=None, ge=0)
    selected_count: int | None = Field(default=None, ge=0)
    durations_ms: dict[str, float] = Field(default_factory=dict)
    fallback_reason: str | None = None
    degradations: list[str] = Field(default_factory=list)


class StudyProcessingRead(BaseModel):
    version: Literal[1]
    source_scope: Literal["selected_documents", "workspace"]
    outcome: Literal["answered", "partial", "contradicted", "unsupported", "premise_unverified", "failed"]
    retrieval_hits: int | None = Field(default=None, ge=0)
    selected_chunks: int | None = Field(default=None, ge=0)
    bound_points: int | None = Field(default=None, ge=0)
    citation_binding: Literal["checked", "not_applicable", "not_evaluated", "failed"]
    claim_assessment: Literal["not_evaluated"]
    cross_source_assessment: Literal["not_applicable", "not_evaluated"]


class ChatResponse(BaseModel):
    study_processing: StudyProcessingRead | None = None
    answer_mode: Literal["auto", "ordinary"] | None = None
    retrieval_summary: RetrievalSummaryRead | None = None
    response: str
    conversation_id: int
    citations: list[RAGCitationRead] = Field(default_factory=list)
    used_knowledge_base: bool = False
    fallback_reason: str | None = None
    kg_used: bool = False
    kg_hits: list[KGEntityRead] = Field(default_factory=list)
    kg_citations: list[KGCitationRead] = Field(default_factory=list)
    evidence_matrix: EvidenceMatrixRead | None = None
    claim_support: list[ClaimSupportRead] = Field(default_factory=list)
    workspace_id: int | None = None
    workspace_key: str | None = None
    workspace_display_name: str | None = None
    workspace_source: str | None = None


class ConversationRenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("title cannot be blank")
        return normalized


class ConversationWorkspaceRequest(BaseModel):
    workspace_key: str = Field(min_length=1, max_length=128)

    @field_validator("workspace_key")
    @classmethod
    def normalize_workspace_key(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("workspace_key cannot be blank")
        return normalized


class WorkspaceRead(BaseModel):
    document_count: int = 0
    id: int
    key: str
    display_name: str
    is_sample: bool

    model_config = ConfigDict(from_attributes=True)


class WorkspaceManagementRead(BaseModel):
    id: int
    key: str
    display_name: str
    status: Literal["active", "archived"]
    owner_username: str
    can_delete: bool


class WorkspaceStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["active", "archived"]


class WorkspaceCreateRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("display_name cannot be blank")
        return normalized


class ConversationBulkDeleteRequest(BaseModel):
    conversation_ids: list[int] = Field(min_length=1)

    @field_validator("conversation_ids")
    @classmethod
    def normalize_conversation_ids(cls, value: list[int]) -> list[int]:
        normalized: list[int] = []
        seen: set[int] = set()
        for item in value:
            if item <= 0:
                raise ValueError("conversation_ids must contain positive integers")
            if item not in seen:
                seen.add(item)
                normalized.append(item)
        return normalized


class BulkDeleteResponse(BaseModel):
    deleted_ids: list[int] = Field(default_factory=list)
    rejected_ids: list[int] = Field(default_factory=list)
    missing_ids: list[int] = Field(default_factory=list)
    failed_ids: list[int] = Field(default_factory=list)
    deleted_count: int = 0


class ConversationAnswerModeRequest(BaseModel):
    answer_mode: Literal["auto", "ordinary"]


class ConversationRead(BaseModel):
    answer_mode: Literal["auto", "ordinary"] | None = None
    id: int
    title: str
    mode: Literal["member-chat", "rag-chat"] = EVIDENCE_CHAT_MODE
    is_archived: bool = False
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    workspace_id: int | None = None
    workspace_key: str | None = None
    workspace_display_name: str | None = None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("mode", mode="before")
    @classmethod
    def legacy_evidence_mode(cls, value: object) -> object:
        return EVIDENCE_CHAT_MODE if value is None else value


class MessageRead(BaseModel):
    id: int
    conversation_id: int
    role: str
    content: str
    endpoint: str | None = None
    meta: dict[str, Any] | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

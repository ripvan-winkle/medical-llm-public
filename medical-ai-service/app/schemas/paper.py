from datetime import datetime

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PaperListItem(BaseModel):
    id: int
    original_filename: str
    title: str | None = None
    focus_direction: str | None = None
    parse_status: str
    pre_read_status: str
    user_status: str
    relevance_level: Literal["high", "partial", "low"] | None = None
    ai_category: str | None = None
    resolved_method_profile: dict[str, str] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PaperListResponse(BaseModel):
    items: list[PaperListItem]
    total: int


class PaperStatistics(BaseModel):
    total: int
    pre_read_done: int
    worth_reading: int


class PaperPanoramaRead(BaseModel):
    overview: dict[str, object] = Field(default_factory=dict)
    research_chain: list[dict[str, object]] = Field(default_factory=list)
    paper_type: str | None = None
    ai_topics: list[str] = Field(default_factory=list)
    method_tags: list[str] = Field(default_factory=list)
    language: str | None = None
    page_count: int | None = None
    analysis_version: int
    source_kind: Literal["ai_draft", "original_guide"] = "ai_draft"


class PaperRead(PaperListItem):
    file_size: int
    parse_error: str | None = None
    pre_read_error: str | None = None
    pre_read_content: dict | None = None
    page_count: int | None = None
    panorama: PaperPanoramaRead | None = None
    method_profile_override: str | None = None
    method_profile_override_reason: str | None = None


class PaperPreReadRequest(BaseModel):
    force: bool = False


class PaperFocusDirectionUpdate(BaseModel):
    focus_direction: str | None = Field(default=None, max_length=100)


class PaperMethodProfileOverrideUpdate(BaseModel):
    profile_id: Literal["clinical", "medical_imaging", "pharmacology", "review_or_reanalysis", "unknown"]
    reason: str = Field(min_length=1, max_length=255)


class PaperReadingMemoryUpdate(BaseModel):
    route: str | None = Field(default=None, max_length=80)
    anchor: str | None = Field(default=None, max_length=255)
    fragment_id: int | None = Field(default=None, ge=1)


class PaperReadingMemoryRead(BaseModel):
    last_route: str | None
    last_anchor: str | None
    read_fragment_ids: list[int]


class PaperFollowUpEvidenceRef(BaseModel):
    kind: Literal["fragment", "method_analysis"]
    id: int = Field(ge=1)


class PaperFollowUpCreate(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    evidence_ref: PaperFollowUpEvidenceRef


class PaperFollowUpRead(BaseModel):
    id: int
    paper_id: int
    fragment_id: int | None
    method_analysis_id: int | None
    question: str
    answer: str
    status: Literal["supported", "not_found", "out_of_scope"]
    contract_version: str | None = None
    reason_code: str | None = None
    source_boundary: Literal["current_evidence", "cross_source"] | None = None
    answer_kind: Literal["grounded_interpretation", "explicit_absence", "refusal", "unavailable"] | None = None
    supporting_span: str | None = None
    scope: dict[str, object] | None = None
    evidence: dict[str, object] | None = None

    model_config = ConfigDict(from_attributes=True)


class PaperUserStatusUpdate(BaseModel):
    user_status: Literal["pending", "pre_read", "worth_reading", "reading", "value_extracted", "not_relevant", "archived"]


class PaperNoteCreate(BaseModel):
    content: str = Field(min_length=1, max_length=10000)
    fragment_id: int | None = Field(default=None, ge=1)
    method_analysis_id: int | None = Field(default=None, ge=1)


class PaperNoteUpdate(BaseModel):
    content: str = Field(min_length=1, max_length=10000)


class PaperNoteRead(BaseModel):
    id: int
    paper_id: int
    fragment_id: int | None
    method_analysis_id: int | None
    content: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PaperFragmentRead(BaseModel):
    id: int
    paper_id: int
    section_title: str
    location_label: str
    location_precision: Literal["page", "section"]
    original_text: str
    ai_draft: dict[str, object] | None = None


class PaperFragmentDraftRead(PaperFragmentRead):
    translation: str
    explanation: str
    terms: list[dict[str, str]]


class PaperMethodAnalysisRead(BaseModel):
    id: int
    paper_id: int
    status: Literal["pending", "running", "succeeded", "failed"]
    prompt_version: str
    model_name: str | None
    profile: dict[str, str]
    content: dict | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class PaperMethodTranslationRequest(BaseModel):
    source_kind: Literal["fact", "interpretation", "evidence"]
    source_key: str = Field(min_length=1, max_length=128)
    source_text: str = Field(min_length=1, max_length=20000)


class PaperMethodTranslationRead(BaseModel):
    id: int
    paper_id: int
    method_analysis_id: int
    source_kind: str
    source_key: str
    source_text: str
    status: Literal["pending", "running", "succeeded", "failed", "timed_out"]
    translated_text: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RecommendedSection(BaseModel):
    section_title: str = Field(max_length=50)
    page_range: str = Field(max_length=80)
    reason: str = Field(max_length=60)


class RelevanceDraft(BaseModel):
    level: Literal["high", "partial", "low"]
    reason: str = Field(max_length=80)


class PanoramaItemDraft(BaseModel):
    text: str | None = Field(default=None, max_length=300)
    evidence_sections: list[str] = Field(default_factory=list, max_length=5)


class PaperPreReadDraft(BaseModel):
    paper_title: str | None = Field(default=None, max_length=512)
    summary_one_line: str | None = Field(default=None, max_length=80)
    research_background: str | None = Field(default=None, max_length=200)
    core_method: str | None = Field(default=None, max_length=200)
    main_results: str | None = Field(default=None, max_length=200)
    limitations: str | None = Field(default=None, max_length=150)
    relevance: RelevanceDraft
    recommended_sections: list[RecommendedSection] = Field(default_factory=list, max_length=5)
    ai_category: Literal["clinical", "imaging", "pharmacy", "unclassified"] = "unclassified"
    suggested_status: Literal["worth_reading", "not_relevant", "archived"] = "not_relevant"
    background: PanoramaItemDraft | None = None
    method: PanoramaItemDraft | None = None
    data_validation: PanoramaItemDraft | None = None
    results: PanoramaItemDraft | None = None
    panorama_limitations: PanoramaItemDraft | None = None
    highlights: PanoramaItemDraft | None = None
    research_chain: list[PanoramaItemDraft] = Field(default_factory=list, max_length=6)
    paper_type: Literal["clinical", "medical_imaging", "pharmacology", "review_or_reanalysis", "unknown", "original_research"] | None = None
    ai_topics: list[str] = Field(default_factory=list, max_length=5)
    method_tags: list[str] = Field(default_factory=list, max_length=5)
    language: Literal["zh", "en", "mixed", "other"] | None = None

    model_config = ConfigDict(extra="forbid")

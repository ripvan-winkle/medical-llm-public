from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.permission_service import VISIBILITY_PRIVATE, validate_visibility


class AddDocumentRequest(BaseModel):
    content: str = Field(min_length=1)
    metadata: dict[str, Any] | None = None
    visibility: str = VISIBILITY_PRIVATE
    workspace_key: str = Field(min_length=1, max_length=128)
    operation_id: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("visibility")
    @classmethod
    def visibility_must_be_valid(cls, value: str) -> str:
        return validate_visibility(value)

    @field_validator("workspace_key")
    @classmethod
    def normalize_workspace_key(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("workspace_key cannot be blank")
        return normalized


class UpdateDocumentVisibilityRequest(BaseModel):
    visibility: str

    @field_validator("visibility")
    @classmethod
    def visibility_must_be_valid(cls, value: str) -> str:
        return validate_visibility(value)


class DocumentBulkDeleteRequest(BaseModel):
    document_ids: list[int] = Field(min_length=1)

    @field_validator("document_ids")
    @classmethod
    def normalize_document_ids(cls, value: list[int]) -> list[int]:
        normalized: list[int] = []
        seen: set[int] = set()
        for item in value:
            if item <= 0:
                raise ValueError("document_ids must contain positive integers")
            if item not in seen:
                seen.add(item)
                normalized.append(item)
        return normalized


class DocumentRead(BaseModel):
    id: int
    user_id: int
    owner_user_id: int
    visibility: str
    team_value: str
    collection: str | None = None
    filename: str | None = None
    source_type: str
    status: str
    chunk_count: int
    meta: dict[str, Any] | None = None
    content_preview: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentListItem(BaseModel):
    id: int
    user_id: int
    owner_user_id: int
    visibility: str
    team_value: str
    collection: str | None = None
    filename: str | None = None
    source_type: str
    status: str
    chunk_count: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentListResponse(BaseModel):
    items: list[DocumentListItem]
    next_cursor: str | None = None
    has_more: bool = False


class DocumentChunkRead(BaseModel):
    id: int
    document_id: int
    chunk_index: int
    vector_id: str
    meta: dict[str, Any] | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentCreateResponse(BaseModel):
    document: DocumentRead
    chunks: list[DocumentChunkRead]
    message: str


class BulkDeleteResponse(BaseModel):
    deleted_ids: list[int] = Field(default_factory=list)
    rejected_ids: list[int] = Field(default_factory=list)
    missing_ids: list[int] = Field(default_factory=list)
    failed_ids: list[int] = Field(default_factory=list)
    deleted_count: int = 0

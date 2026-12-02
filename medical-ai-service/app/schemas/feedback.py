from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class FeedbackCreate(BaseModel):
    feedback_type: Literal["positive", "negative"]
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    citations: list[dict[str, Any]] | None = None
    chat_mode: str | None = None
    conversation_id: int | None = None
    message_id: int | None = None


class FeedbackCreateResponse(BaseModel):
    id: int


class FeedbackListItem(BaseModel):
    id: int
    user_id: int
    team_value: str
    feedback_type: str
    question: str
    answer: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FeedbackListResponse(BaseModel):
    total: int
    items: list[FeedbackListItem]

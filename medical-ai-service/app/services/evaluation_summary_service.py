from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class EvaluationSummary(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    evaluated_at: datetime
    dataset: str = Field(min_length=1, max_length=240)
    corpus: str = Field(min_length=1, max_length=240)
    model: str = Field(min_length=1, max_length=240)
    configuration: str = Field(min_length=1, max_length=500)
    sample_count: int = Field(gt=0, strict=True)
    metrics: dict[str, float] = Field(min_length=1, max_length=30)
    source: str = Field(min_length=1, max_length=500)

    @field_validator('dataset', 'corpus', 'model', 'configuration', 'source')
    @classmethod
    def non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError('provenance cannot be blank')
        return value

    @field_validator('evaluated_at')
    @classmethod
    def dated_report(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError('evaluation date needs a timezone')
        return value

    @field_validator('metrics')
    @classmethod
    def named_metrics(cls, value: dict[str, float]) -> dict[str, float]:
        if any(not key.strip() or len(key) > 100 for key in value):
            raise ValueError('invalid metric name')
        return value


class AuditedEvaluationArtifact(EvaluationSummary):
    audited: Literal[True]


def load_evaluation_summary(path: str | None) -> EvaluationSummary | None:
    if not path:
        return None
    try:
        report_path = Path(path)
        if report_path.stat().st_size > 64 * 1024:
            return None
        artifact = AuditedEvaluationArtifact.model_validate_json(report_path.read_text(encoding='utf-8'))
        return EvaluationSummary.model_validate(artifact.model_dump(exclude={'audited'}))
    except (OSError, UnicodeError, ValidationError, ValueError):
        return None

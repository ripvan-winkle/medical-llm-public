from fastapi import APIRouter

from app.core.config import settings
from app.services.evaluation_summary_service import EvaluationSummary, load_evaluation_summary

router = APIRouter()


@router.get('/latest', response_model=EvaluationSummary | None)
def latest_evaluation() -> EvaluationSummary | None:
    return load_evaluation_summary(settings.EVALUATION_SUMMARY_PATH)

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.db.models import User
from app.schemas.feedback import FeedbackCreate, FeedbackCreateResponse, FeedbackListResponse
from app.services.feedback_service import create_feedback, export_bad_cases, list_feedbacks, require_feedback_admin

router = APIRouter()


@router.post("/feedback", response_model=FeedbackCreateResponse, status_code=201)
def post_feedback(
    request: FeedbackCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    feedback = create_feedback(db, current_user, request)
    return {"id": feedback.id}


@router.get("/feedback", response_model=FeedbackListResponse)
def get_feedback(
    feedback_type: str | None = Query(default=None, alias="type"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    total, items = list_feedbacks(db, current_user, feedback_type=feedback_type, limit=limit, offset=offset)
    return {"total": total, "items": items}


@router.get("/feedback/export")
def export_feedback(
    feedback_type: str = Query(default="negative", alias="type"),
    team: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_feedback_admin(current_user)
    return StreamingResponse(
        export_bad_cases(db, current_user, feedback_type=feedback_type, team=team),
        media_type="application/x-ndjson",
    )

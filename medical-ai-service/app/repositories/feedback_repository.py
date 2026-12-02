from __future__ import annotations

from sqlalchemy.orm import Query, Session

from app.db.models import MessageFeedback, User
from app.services.permission_service import ROLE_SUPER_ADMIN, validate_team_value


class FeedbackRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create_feedback(self, feedback: MessageFeedback) -> MessageFeedback:
        self.db.add(feedback)
        self.db.commit()
        self.db.refresh(feedback)
        return feedback

    def build_scoped_query(
        self,
        user: User,
        feedback_type: str | None = None,
        team: str | None = None,
    ) -> Query:
        query = self.db.query(MessageFeedback)
        if feedback_type:
            query = query.filter(MessageFeedback.feedback_type == feedback_type)
        if user.role == ROLE_SUPER_ADMIN:
            if team:
                query = query.filter(MessageFeedback.team_value == validate_team_value(team))
        else:
            query = query.filter(MessageFeedback.team_value == user.team_value)
        return query

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, JSON, String, Text

from app.common.time import utc_now_naive
from app.db.session import Base


class MessageFeedback(Base):
    __tablename__ = "message_feedbacks"
    __table_args__ = (
        CheckConstraint("feedback_type IN ('positive', 'negative')", name="ck_message_feedbacks_type"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    team_value = Column(String(64), nullable=False, index=True)
    conversation_id = Column(
        Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True)
    feedback_type = Column(String(16), nullable=False, index=True)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    citations = Column(JSON, nullable=True)
    chat_mode = Column(String(32), nullable=True)
    created_at = Column(DateTime, default=utc_now_naive, nullable=False, index=True)

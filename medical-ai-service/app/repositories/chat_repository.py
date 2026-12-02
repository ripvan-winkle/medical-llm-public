from __future__ import annotations

from sqlalchemy.orm import Session

from app.common.time import utc_now_naive
from app.db.models import Conversation, Message


class ChatRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_user_conversation(self, conversation_id: int, user_id: int) -> Conversation | None:
        return (
            self.db.query(Conversation)
            .filter(Conversation.id == conversation_id, Conversation.user_id == user_id)
            .first()
        )

    def get_conversations_by_ids(self, conversation_ids: list[int]) -> list[Conversation]:
        if not conversation_ids:
            return []
        return (
            self.db.query(Conversation)
            .filter(Conversation.id.in_(conversation_ids))
            .all()
        )

    def create_conversation(self, user_id: int, title: str) -> Conversation:
        conversation = Conversation(user_id=user_id, title=title)
        self.db.add(conversation)
        self.db.commit()
        self.db.refresh(conversation)
        return conversation

    def update_conversation_title(self, conversation: Conversation, title: str) -> Conversation:
        conversation.title = title
        conversation.updated_at = utc_now_naive()
        self.db.commit()
        self.db.refresh(conversation)
        return conversation

    def toggle_archive(self, conversation: Conversation) -> Conversation:
        conversation.is_archived = not conversation.is_archived
        conversation.updated_at = utc_now_naive()
        self.db.commit()
        self.db.refresh(conversation)
        return conversation

    def delete_conversation(self, conversation: Conversation) -> None:
        self.db.delete(conversation)

    def delete_conversations(self, conversations: list[Conversation]) -> None:
        for conversation in conversations:
            self.db.delete(conversation)

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()

    def list_conversations(self, user_id: int, include_archived: bool) -> list[Conversation]:
        query = self.db.query(Conversation).filter(Conversation.user_id == user_id)
        if not include_archived:
            query = query.filter(Conversation.is_archived.is_(False))
        return query.order_by(Conversation.updated_at.desc()).all()

    def create_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        endpoint: str | None = None,
        metadata: dict | None = None,
        generation_completed: bool = False,
    ) -> Message:
        message = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            endpoint=endpoint,
            meta=metadata,
            generation_completed=generation_completed and role == "assistant" and bool(content.strip()),
        )
        self.db.add(message)
        conversation = self.db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conversation:
            conversation.updated_at = utc_now_naive()
        self.db.commit()
        self.db.refresh(message)
        return message

    def list_messages(self, conversation_id: int) -> list[Message]:
        return (
            self.db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
            .all()
        )

    def update_message_metadata(self, message: Message, metadata: dict) -> Message:
        message.meta = metadata
        self.db.commit()
        self.db.refresh(message)
        return message

from sqlalchemy.orm import Session

from app.db.models import Conversation, Message, User
from app.repositories import ChatRepository


def build_conversation_title(message: str) -> str:
    normalized = " ".join(message.split())
    if not normalized:
        return "新会话"
    return normalized[:40]


def get_or_create_conversation(
    db: Session,
    user_id: int,
    message: str,
    conversation_id: int | None = None,
) -> Conversation:
    repository = ChatRepository(db)
    if conversation_id is not None:
        conversation = repository.get_user_conversation(conversation_id, user_id)
        if conversation:
            return conversation
        raise ValueError("Conversation not found")

    return repository.create_conversation(user_id, build_conversation_title(message))


def add_message(
    db: Session,
    conversation_id: int,
    role: str,
    content: str,
    endpoint: str | None = None,
    metadata: dict | None = None,
    generation_completed: bool = False,
) -> Message:
    repository = ChatRepository(db)
    return repository.create_message(conversation_id, role, content, endpoint=endpoint, metadata=metadata, generation_completed=generation_completed)


def get_user_conversation(db: Session, user_id: int, conversation_id: int) -> Conversation:
    repository = ChatRepository(db)
    conversation = repository.get_user_conversation(conversation_id, user_id)
    if not conversation:
        raise ValueError("Conversation not found")
    return conversation


def list_conversations(db: Session, user_id: int, include_archived: bool = False) -> list[Conversation]:
    repository = ChatRepository(db)
    return repository.list_conversations(user_id, include_archived)


def rename_conversation(db: Session, user_id: int, conversation_id: int, title: str) -> Conversation:
    repository = ChatRepository(db)
    conversation = get_user_conversation(db, user_id, conversation_id)
    return repository.update_conversation_title(conversation, title)


def archive_conversation(db: Session, user_id: int, conversation_id: int) -> Conversation:
    repository = ChatRepository(db)
    conversation = get_user_conversation(db, user_id, conversation_id)
    return repository.toggle_archive(conversation)


def delete_conversation(db: Session, user_id: int, conversation_id: int) -> None:
    repository = ChatRepository(db)
    user = db.query(User).filter_by(id=user_id, is_active=True).with_for_update().populate_existing().one_or_none()
    conversation = (db.query(Conversation).filter_by(id=conversation_id, user_id=user_id)
                    .with_for_update().populate_existing().one_or_none())
    if user is None or conversation is None:
        raise ValueError("Conversation not found")
    repository.delete_conversation(conversation)
    repository.commit()


def delete_conversations(
    db: Session,
    user_id: int,
    conversation_ids: list[int],
) -> dict[str, int | list[int]]:
    repository = ChatRepository(db)
    normalized_ids = list(dict.fromkeys(conversation_ids))
    user = db.query(User).filter_by(id=user_id, is_active=True).with_for_update().populate_existing().one_or_none()
    if user is None:
        raise ValueError("User not found")
    conversations = (db.query(Conversation).filter(Conversation.id.in_(sorted(normalized_ids)))
                     .order_by(Conversation.id).with_for_update().populate_existing().all())
    conversation_by_id = {conversation.id: conversation for conversation in conversations}

    deletable: list[Conversation] = []
    deleted_ids: list[int] = []
    rejected_ids: list[int] = []
    missing_ids: list[int] = []

    for conversation_id in normalized_ids:
        conversation = conversation_by_id.get(conversation_id)
        if conversation is None:
            missing_ids.append(conversation_id)
            continue
        if conversation.user_id != user_id:
            rejected_ids.append(conversation_id)
            continue
        deletable.append(conversation)
        deleted_ids.append(conversation_id)

    if deletable:
        try:
            repository.delete_conversations(deletable)
            repository.commit()
        except Exception:
            repository.rollback()
            raise

    return {
        "deleted_ids": deleted_ids,
        "rejected_ids": rejected_ids,
        "missing_ids": missing_ids,
        "failed_ids": [],
        "deleted_count": len(deleted_ids),
    }


def list_messages(db: Session, user_id: int, conversation_id: int) -> list[Message]:
    repository = ChatRepository(db)
    get_user_conversation(db, user_id, conversation_id)
    return repository.list_messages(conversation_id)


def update_message_metadata(db: Session, message: Message, metadata: dict) -> Message:
    return ChatRepository(db).update_message_metadata(message, metadata)

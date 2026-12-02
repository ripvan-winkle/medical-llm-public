from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.paper import PaperFragment, PaperReadingMemory
from app.services.paper_service import get_owned_paper


def reading_memory_payload(memory: PaperReadingMemory | None) -> dict:
    return {"last_route": memory.last_route if memory else None, "last_anchor": memory.last_anchor if memory else None, "read_fragment_ids": memory.read_fragment_ids if memory else []}


def get_reading_memory(db: Session, user_id: int, paper_id: int) -> PaperReadingMemory | None:
    if get_owned_paper(db, user_id, paper_id) is None:
        raise ValueError("论文不存在")
    return db.scalar(select(PaperReadingMemory).where(PaperReadingMemory.user_id == user_id, PaperReadingMemory.paper_id == paper_id))


def update_reading_memory(db: Session, user_id: int, paper_id: int, *, route: str | None, anchor: str | None, fragment_id: int | None) -> PaperReadingMemory:
    if get_owned_paper(db, user_id, paper_id) is None:
        raise ValueError("论文不存在")
    if fragment_id is not None and db.scalar(select(PaperFragment).where(PaperFragment.id == fragment_id, PaperFragment.paper_id == paper_id)) is None:
        raise ValueError("片段不存在")
    memory = db.scalar(select(PaperReadingMemory).where(PaperReadingMemory.user_id == user_id, PaperReadingMemory.paper_id == paper_id))
    if memory is None:
        memory = PaperReadingMemory(user_id=user_id, paper_id=paper_id, read_fragment_ids=[])
        db.add(memory)
    memory.last_route = route
    memory.last_anchor = anchor
    if fragment_id is not None and fragment_id not in memory.read_fragment_ids:
        memory.read_fragment_ids = [*memory.read_fragment_ids, fragment_id]
    db.commit()
    db.refresh(memory)
    return memory

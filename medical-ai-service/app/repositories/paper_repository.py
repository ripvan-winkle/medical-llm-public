from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from app.db.models.paper import Paper


def list_papers_for_user(db: Session, user_id: int, *, status_filter: str | None, limit: int, offset: int) -> tuple[list[Paper], int]:
    filters = [Paper.user_id == user_id]
    if status_filter == "pre_read_done":
        filters.append(Paper.pre_read_status == "pre_read_done")
    elif status_filter in {"worth_reading", "pre_read"}:
        filters.append(Paper.user_status == status_filter)
    papers = db.scalars(
        select(Paper).options(selectinload(Paper.pre_read)).where(*filters).order_by(Paper.updated_at.desc(), Paper.id.desc()).offset(offset).limit(limit)
    ).all()
    total = db.scalar(select(func.count()).select_from(Paper).where(*filters)) or 0
    return list(papers), total


def paper_statistics_for_user(db: Session, user_id: int) -> dict[str, int]:
    total, pre_read_done, worth_reading = db.execute(
        select(
            func.count(Paper.id),
            func.coalesce(func.sum(case((Paper.pre_read_status == "pre_read_done", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Paper.user_status == "worth_reading", 1), else_=0)), 0),
        ).where(Paper.user_id == user_id)
    ).one()
    return {"total": total, "pre_read_done": pre_read_done, "worth_reading": worth_reading}


def get_paper_for_user(db: Session, user_id: int, paper_id: int) -> Paper | None:
    return db.scalar(select(Paper).options(selectinload(Paper.pre_read), selectinload(Paper.parse)).where(Paper.id == paper_id, Paper.user_id == user_id))

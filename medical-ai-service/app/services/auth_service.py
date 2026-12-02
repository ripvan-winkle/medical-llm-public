from sqlalchemy.orm import Session

from app.core.security import get_password_hash, verify_password
from app.db.models import User
from app.services.permission_service import ROLE_USER, TEAM_ACADEMIC_RESEARCH


def get_user_by_username(db: Session, username: str) -> User | None:
    return db.query(User).filter(User.username == username).first()


def get_user_by_id(db: Session, user_id: int) -> User | None:
    return db.query(User).filter(User.id == user_id).first()


def create_user(db: Session, username: str, password: str) -> User:
    user = User(
        username=username,
        hashed_password=get_password_hash(password),
        role=ROLE_USER,
        team_value=TEAM_ACADEMIC_RESEARCH,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    user = get_user_by_username(db, username)
    if not user or not user.is_active or user.is_guest:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user

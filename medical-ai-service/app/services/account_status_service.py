"""Internal account status transaction; callers must authorize the actor first."""

from sqlalchemy.orm import Session

from app.db.models import User


class AccountStatusError(RuntimeError):
    pass


def set_account_active(db: Session, user_id: int, active: bool) -> tuple[bool, int]:
    """Own the transaction; never call from an existing transaction."""
    if (
        db.in_transaction()
        or type(user_id) is not int
        or user_id <= 0
        or type(active) is not bool
    ):
        raise AccountStatusError("invalid_transaction_or_input")
    try:
        user = (
            db.query(User)
            .filter(User.id == user_id)
            .with_for_update()
            .populate_existing()
            .one_or_none()
        )
        if user is None:
            raise AccountStatusError("user_unavailable")
        if user.is_active is not active:
            user.is_active = active
            user.authorization_revision += 1
        revision = user.authorization_revision
        db.flush()
    except Exception:
        db.rollback()
        raise
    try:
        db.commit()
    except Exception:
        raise AccountStatusError("commit_unknown") from None
    return active, revision

from __future__ import annotations

from dataclasses import dataclass

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.core.config import settings
from app.db.session import engine


@dataclass(frozen=True)
class DatabaseReadiness:
    database: str
    schema: str
    detail: str | None = None

    @property
    def ready(self) -> bool:
        return self.database == "ok" and self.schema == "head"

    def as_dict(self) -> dict[str, str]:
        result = {"database": self.database, "schema": self.schema}
        if self.detail:
            result["detail"] = self.detail
        return result


def probe_database_readiness() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            current = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one_or_none()
    except Exception as exc:
        return DatabaseReadiness("error", "not_checked", str(exc)).as_dict()

    try:
        config = Config(str(settings.SERVICE_ROOT / "alembic.ini"))
        script = ScriptDirectory.from_config(config)
        head = script.get_current_head()
    except Exception as exc:
        return DatabaseReadiness("ok", "not_checked", str(exc)).as_dict()

    if current != head:
        return DatabaseReadiness(
            "ok", "outdated", f"current={current or 'none'}, head={head}"
        ).as_dict()
    return DatabaseReadiness("ok", "head").as_dict()

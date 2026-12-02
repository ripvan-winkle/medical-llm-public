"""Add closed request-boundary foundation without deleting legacy audit."""

import sqlalchemy as sa
from alembic import op

revision = "20261116_0024"
down_revision = "20261116_0023"
branch_labels = None
depends_on = None


def _columns(table):
    return {item["name"]: item for item in sa.inspect(op.get_bind()).get_columns(table)}


def _check_column(table, name, kind, nullable, *, default=None, length=None):
    col = _columns(table).get(name)
    if (not col or not isinstance(col["type"], kind) or col["nullable"] is not nullable
        or (length is not None and getattr(col["type"], "length", None) != length)
        or (default is not None and str(col.get("default")).strip("'\"") != default)):
        raise RuntimeError(f"unexpected {table}.{name} shape")


def _check_attempts(bind):
    cols = _columns("protected_attempts")
    required = {"attempt_id", "user_id", "conversation_id", "workspace_id", "slot_id", "executor_id",
                "process_id", "started_ns", "deadline_ns", "payload_hash", "dependencies", "state", "created_at"}
    if set(cols) != required:
        raise RuntimeError("partial attempt table requires manual recovery")
    for name, length in (("attempt_id", 64), ("slot_id", 64), ("executor_id", 64), ("process_id", 64), ("payload_hash", 64), ("state", 24)):
        _check_column("protected_attempts", name, sa.String, False, length=length)
    for name in ("user_id", "conversation_id", "workspace_id"):
        _check_column("protected_attempts", name, sa.Integer, False)
    for name in ("started_ns", "deadline_ns"):
        _check_column("protected_attempts", name, sa.BigInteger, False)
    _check_column("protected_attempts", "dependencies", sa.JSON, False)
    _check_column("protected_attempts", "created_at", sa.DateTime, False)
    inspector = sa.inspect(bind)
    if inspector.get_pk_constraint("protected_attempts").get("constrained_columns") != ["attempt_id"]:
        raise RuntimeError("attempt primary key mismatch")
    unique = inspector.get_unique_constraints("protected_attempts") + [
        index for index in inspector.get_indexes("protected_attempts") if index.get("unique")]
    if not any(item.get("column_names") == ["slot_id"] for item in unique):
        raise RuntimeError("slot uniqueness missing")


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "mysql":
        raise RuntimeError("request boundary migration requires isolated MySQL")
    initial = sa.inspect(bind)
    for name in ("id", "document_id", "user_id"):
        _check_column("evidence_admissions", name, sa.Integer, False)
    for name, length in (("collection", 128), ("call_id", 64), ("attempt_id", 64), ("worker_id", 128)):
        _check_column("evidence_admissions", name, sa.String, False, length=length)
    _check_column("evidence_admissions", "created_at", sa.DateTime, False)
    if initial.get_pk_constraint("evidence_admissions").get("constrained_columns") != ["id"]:
        raise RuntimeError("legacy audit primary key mismatch")
    legacy_unique = initial.get_unique_constraints("evidence_admissions") + [
        item for item in initial.get_indexes("evidence_admissions") if item.get("unique")]
    if not any(item.get("column_names") == ["attempt_id", "document_id"] for item in legacy_unique):
        raise RuntimeError("legacy audit uniqueness missing")
    fks = [fk for fk in initial.get_foreign_keys("evidence_admissions") if "document_id" in fk["constrained_columns"]]
    if len(fks) > 1:
        raise RuntimeError("ambiguous legacy document FK")
    if fks:
        fk = fks[0]
        if (not fk.get("name") or fk["constrained_columns"] != ["document_id"]
            or fk["referred_table"] != "documents" or fk.get("referred_columns") != ["id"]
            or (fk.get("options") or {}).get("ondelete", "RESTRICT").upper() not in {"RESTRICT", "NO ACTION"}):
            raise RuntimeError("unexpected legacy document FK")
    else:
        raise RuntimeError("missing legacy FK; prior state requires manual reconciliation")
    for table in ("users", "conversations", "research_workspaces", "documents"):
        columns = _columns(table)
        if "authorization_revision" not in columns:
            op.add_column(table, sa.Column("authorization_revision", sa.Integer(), nullable=False, server_default="1"))
        _check_column(table, "authorization_revision", sa.Integer, False, default="1")
    if "source_generation" not in _columns("documents"):
        op.add_column("documents", sa.Column("source_generation", sa.String(36), nullable=True))
    _check_column("documents", "source_generation", sa.String, True, length=36)
    columns = _columns("evidence_admissions")
    if "document_id" not in columns or columns["document_id"]["nullable"]:
        raise RuntimeError("legacy document identity must remain non-null")
    if "document_generation" not in columns:
        op.add_column("evidence_admissions", sa.Column("document_generation", sa.String(36), nullable=True))
    _check_column("evidence_admissions", "document_id", sa.Integer, False)
    _check_column("evidence_admissions", "document_generation", sa.String, True, length=36)
    inspector = sa.inspect(bind)
    if not inspector.has_table("protected_attempts"):
        op.create_table(
            "protected_attempts",
            sa.Column("attempt_id", sa.String(64), primary_key=True),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("conversation_id", sa.Integer(), nullable=False),
            sa.Column("workspace_id", sa.Integer(), nullable=False),
            sa.Column("slot_id", sa.String(64), nullable=False, unique=True),
            sa.Column("executor_id", sa.String(64), nullable=False),
            sa.Column("process_id", sa.String(64), nullable=False),
            sa.Column("started_ns", sa.BigInteger(), nullable=False),
            sa.Column("deadline_ns", sa.BigInteger(), nullable=False),
            sa.Column("payload_hash", sa.String(64), nullable=False),
            sa.Column("dependencies", sa.JSON(), nullable=False),
            sa.Column("state", sa.String(24), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
    _check_attempts(bind)
    if fks:
        current_fks = sa.inspect(bind).get_foreign_keys("evidence_admissions")
        if fks[0] not in current_fks:
            raise RuntimeError("legacy FK changed during migration")
        op.drop_constraint(fks[0]["name"], "evidence_admissions", type_="foreignkey")
        if any("document_id" in fk["constrained_columns"] for fk in sa.inspect(bind).get_foreign_keys("evidence_admissions")):
            raise RuntimeError("legacy FK still present")


def downgrade():
    raise RuntimeError("disable protected entry points; automatic downgrade is prohibited")

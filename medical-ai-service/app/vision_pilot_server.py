"""Run the opt-in Vision E3 pilot against an explicitly bound local database."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import stat
import sys
from uuid import UUID


def read_private(path: Path) -> dict:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), encoding="utf-8") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
            raise ValueError("pilot configuration requires a regular mode 0600 file")
        return json.load(file)


def loopback_only(event, args):
    if event == "socket.getaddrinfo" and args[0] not in (None, "localhost", "127.0.0.1", "::1"):
        raise PermissionError("non-loopback pilot DNS denied")
    if event in ("socket.connect", "socket.bind") and isinstance(args[1], tuple):
        if args[1][0] not in ("localhost", "127.0.0.1", "::1"):
            raise PermissionError("non-loopback pilot socket denied")


def run(config_path: Path):
    configuration = read_private(config_path)
    root = config_path.resolve().parent
    keys = root / "credentials.json"
    private = read_private(keys)
    ports = {name: configuration[name] for name in ("api_port", "mysql_port", "milvus_port", "redis_port", "fixture_port")}
    if len(set(ports.values())) != len(ports) or any(
        type(port) is not int or port in {3306, 6379, 19530, 52682, 52764, 52765} or not 1024 <= port <= 65535
        for port in ports.values()
    ):
        raise ValueError("use distinct dedicated pilot loopback ports")
    expected_uuid = str(UUID(configuration["mysql_server_uuid"]))
    token_path = Path(configuration["tokenizer_path"]).resolve(strict=True)
    embedding = Path(configuration["embedding_path"]).resolve(strict=True)
    materials = Path(configuration["materials_manifest"]).resolve(strict=True)
    if not token_path.is_file() or not embedding.is_dir() or not materials.is_file():
        raise ValueError("pilot requires local embedding, tokenizer and material fingerprints")
    sys.addaudithook(loopback_only)
    os.environ.update(
        MYSQL_HOST="127.0.0.1", MYSQL_USER=configuration["mysql_user"], MYSQL_DATABASE="vision_e3",
        MYSQL_PORT=str(ports["mysql_port"]), MYSQL_PASSWORD=private["mysql"],
        MILVUS_HOST="127.0.0.1", MILVUS_PORT=str(ports["milvus_port"]),
        MILVUS_COLLECTION_NAME="vision_v64_default", MILVUS_WORKSPACE_PREFIX="v64_",
        REDIS_HOST="127.0.0.1", REDIS_PORT=str(ports["redis_port"]), REDIS_DB="0",
        EMBEDDING_PROVIDER="qwen3", EMBEDDING_DEVICE="cpu", EMBEDDING_QWEN3_MODEL=str(embedding),
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
        PYTHON_DOTENV_DISABLED="true", METRICS_STORE_BACKEND="memory",
        LLM_PROVIDER="qwen", QWEN_MODEL="qwen3.8-flash", DASHSCOPE_API_KEY="synthetic-qwen-s2",
        QWEN_PROTECTED_BASE_URL=f"http://127.0.0.1:{ports['fixture_port']}/compatible-mode/v1",
        QWEN_PROTECTED_REGION="loopback", PROTECTED_RAG_ENABLED="true", WEB_CONCURRENCY="1",
        RERANKER_PROVIDER="keyword", RAG_HYBRID_ENABLED="false", RAG_TOP_K="3", RAG_MIN_SCORE="0.55",
        UPLOAD_DIR=str(root / "uploads"),
    )
    del private

    from app import single_worker_server
    from app.ai.llm.impl import qwen38_budget
    from app.ai.llm.protected_factory import protected_provider_configured
    from app.ai.rag.rag_service import rag_service
    from app.api.vision_pilot import create_vision_app
    from app.db.models import ResearchWorkspace, User
    from app.db.session import SessionLocal, engine
    from app.services.workspace_service import create_owned_workspace
    from pymilvus import connections
    from redis import Redis
    import uvicorn

    worker = root / "worker.lock"
    fd = os.open(worker, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    single_worker_server.lock_path = lambda: str(worker)
    os.environ["MEDICAL_RAG_LOCK_FD"] = str(fd)
    try:
        if not single_worker_server.single_worker_guard():
            raise RuntimeError("pilot requires its dedicated worker lock")
        qwen38_budget.TOKENIZER_PATH = token_path
        if not protected_provider_configured():
            raise RuntimeError("pinned loopback provider assets failed verification")
        with engine.connect() as db:
            target = tuple(db.exec_driver_sql("SELECT DATABASE(),@@server_uuid").one())
            revision = db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
            if target != ("vision_e3", expected_uuid) or revision != "20261120_0030":
                raise RuntimeError("pilot database identity or migration does not match")
        Redis(host="127.0.0.1", port=ports["redis_port"], socket_timeout=4).ping()
        connections.connect(alias="vision-health", host="127.0.0.1", port=str(ports["milvus_port"]), timeout=5)
        with SessionLocal() as db:
            owner = db.query(User).filter_by(username="vision-e3-internal").one_or_none()
            if owner is None:
                if db.query(User.id).first() is not None:
                    raise RuntimeError("pilot bootstrap requires a dedicated database")
                owner = User(username="vision-e3-internal", hashed_password="!", role="user",
                             team_value="academic_research")
                db.add(owner)
                db.commit()
            workspace = db.query(ResearchWorkspace).filter_by(key="vision-chest-x-ray", owner_user_id=owner.id).one_or_none()
            if workspace is None:
                workspace = create_owned_workspace(db, owner, "Vision Chest X-Ray")
            if (workspace.key != "vision-chest-x-ray" or workspace.is_sample or workspace.status != "active"
                or not owner.is_active or owner.is_guest or owner.role != "user"):
                raise RuntimeError("pilot workspace or owner does not match")
            workspace_id = workspace.id
        app = create_vision_app(SessionLocal, workspace_id=workspace_id, secrets_path=keys,
                                materials=json.loads(materials.read_text()), rag_service=rag_service)

        @app.get("/health")
        async def health():
            return {"api": "vision-e3-v1", "status": "ok", "loopback_model": True,
                    "workspace_id": workspace_id, "schema": revision}

        uvicorn.run(app, host="127.0.0.1", port=ports["api_port"], log_level="warning", access_log=False)
    finally:
        os.close(fd)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("configuration", type=Path)
    run(parser.parse_args().configuration)

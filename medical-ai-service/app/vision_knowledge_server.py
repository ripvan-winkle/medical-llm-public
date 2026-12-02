"""Start the V6.6 query-only service on an explicitly isolated local instance."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import sys
import time
from pathlib import Path
from collections import Counter
from urllib.parse import urlsplit
from uuid import UUID

from app.vision_pilot_server import read_private

SCHEMA_REVISION = "20261121_0031"
DB_SCHEMA = "vision_knowledge"
BEIJING_HOST = re.compile(r"[a-z0-9-]{1,63}\.cn-beijing\.maas\.aliyuncs\.com")
LOCAL = {"127.0.0.1", "::1", "localhost"}
RESERVED_PORTS = {3306, 6379, 19530, 52682, 52764, 52765, 52768}
TEACHING_TRIAL_MODES = {"trial-fixture", "trial-beijing"}


def restrict_network(host: str | None) -> None:
    upstream = {row[4][0] for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)} if host else set()

    def guard(event, args):
        if event == "socket.getaddrinfo":
            name = args[0].decode("ascii") if isinstance(args[0], bytes) else args[0]
            if name not in LOCAL | upstream | {None, host}:
                raise PermissionError("Vision Knowledge DNS denied")
        if event in ("socket.connect", "socket.bind") and isinstance(args[1], tuple):
            address, port = args[1][:2]
            if address not in LOCAL and (event != "socket.connect" or address not in upstream or port != 443):
                raise PermissionError("Vision Knowledge socket denied")

    sys.addaudithook(guard)


def endpoint(configuration, credentials) -> tuple[str, str, str | None]:
    provider_url = credentials["qwen_base_url"]
    key = credentials["qwen"]
    if configuration["mode"] in {"fixture", "trial-fixture"}:
        parsed = urlsplit(provider_url)
        if key != "synthetic-qwen-s2" or not parsed.port or (
            provider_url != f"http://127.0.0.1:{parsed.port}/compatible-mode/v1"
        ):
            raise ValueError("fixture requires its own loopback Qwen endpoint")
        return "loopback", provider_url, None
    if configuration["mode"] not in {"beijing", "trial-beijing"} or key == "synthetic-qwen-s2" or not key:
        raise ValueError("unapproved Vision Knowledge provider configuration")
    host = urlsplit(provider_url).hostname
    if (
        not host or not BEIJING_HOST.fullmatch(host)
        or provider_url != f"https://{host}/compatible-mode/v1"
        or hashlib.sha256(provider_url.encode()).hexdigest() != configuration["endpoint_sha256"]
    ):
        raise ValueError("dedicated Beijing endpoint fingerprint mismatch")
    return "cn-beijing", provider_url, host


def freeze_materials(configuration):
    from app.services.vision_knowledge import Material
    from app.services.vision_knowledge_security import digest

    corpus_path = Path(configuration["corpus_path"]).resolve(strict=True)
    raw = corpus_path.read_bytes()
    if digest(raw) != configuration["corpus_sha256"]:
        raise ValueError("approved material manifest fingerprint mismatch")
    corpus = json.loads(raw)
    labels = [item["label"] for item in corpus]
    base_labels = ["E1", "E2", "E3", "E4", "E5"]
    teaching_trial = configuration.get("mode") in TEACHING_TRIAL_MODES
    expected = Counter(base_labels)
    if teaching_trial:
        counts = Counter(labels)
        if counts not in (expected, expected + Counter(["E4"])):
            raise ValueError("trial requires the five frozen labels and at most one E4 supplement")
    elif labels != base_labels:
        raise ValueError("approved materials must cover the five frozen labels")
    ledger_path = Path(configuration["verification_path"]).resolve(strict=True)
    ledger_raw = ledger_path.read_bytes()
    if digest(ledger_raw) != configuration["verification_sha256"]:
        raise ValueError("approved verification ledger fingerprint mismatch")
    ledger = json.loads(ledger_raw)
    records = {row["filename"]: row for row in ledger["ingested"]}
    intent_path = Path(configuration["intent_catalog_path"]).resolve(strict=True)
    intent_raw = intent_path.read_bytes()
    if digest(intent_raw) != configuration["intent_catalog_sha256"]:
        raise ValueError("approved intent catalog fingerprint mismatch")
    intent_catalog = json.loads(intent_raw)
    intent_key = "file" if teaching_trial else "label"
    if (set(intent_catalog) != {item[intent_key] for item in corpus}
            or len({item["file"] for item in corpus}) != len(corpus)):
        raise ValueError("intent catalog must cover distinct frozen materials")
    materials = []
    for item in corpus:
        filename = item["file"]
        if filename != Path(filename).name or digest((corpus_path.parent / filename).read_bytes()) != item["pdf_sha256"]:
            raise ValueError("approved PDF fingerprint mismatch")
        row = records[filename]
        matches = [chunk for chunk in row["chunks"] if chunk["excerpt_sha256"] == item["source_excerpt_sha256"]]
        chunk, = matches
        if item["local_page"] != chunk["page_start"] or chunk["page_end"] != chunk["page_start"]:
            raise ValueError("approved excerpt location mismatch")
        tags = intent_catalog[item[intent_key]]
        required_tags = {"chunk_sha256", "definition", "sign"}
        if ((set(tags) != required_tags and (not teaching_trial or set(tags) != required_tags | {"symptom"}))
                or tags["chunk_sha256"] != chunk["chunk_sha256"]):
            raise ValueError("intent catalog does not bind to the frozen chunk")
        definitions, signs, symptoms = tags["definition"], tags["sign"], tags.get("symptom", [])
        if (not any((definitions, signs, symptoms)) or (not teaching_trial and not definitions) or any(
            type(ids) is not list or any(type(identifier) is not int or identifier < 1 for identifier in ids)
            or len(ids) != len(set(ids)) for ids in (definitions, signs, symptoms)
        )):
            raise ValueError("invalid frozen sentence IDs")
        materials.append(Material(
            filename, item["label"], item["topic"], item["title"], item["local_edition"], item["publisher_locator"],
            item["uri"], item["local_page"], chunk["chunk_index"], chunk["chunk_sha256"], item["source_excerpt_sha256"],
            item["authors"], item["license_uri"], item["upstream_version"],
            tuple(definitions), tuple(signs), tuple(symptoms),
        ))
    if teaching_trial:
        for label in base_labels:
            items = [item for item in materials if item.label == label]
            if (len({item.topic for item in items}) != 1
                    or sum(bool(item.definition_ids) for item in items) != 1
                    or sum(bool(item.sign_ids) for item in items) > 1
                    or sum(bool(item.symptom_ids) for item in items) > 1):
                raise ValueError("trial must resolve each teaching intent to a unique frozen source")
        if len(materials) == 6:
            supplement, = (item for item in materials if item.label == "E4" and not item.definition_ids)
            if not supplement.symptom_ids or supplement.sign_ids:
                raise ValueError("the extra E4 file must be a symptom-only supplement")
    return materials


def acceptance_window(configuration, permit_path):
    from app.db.models import ChatOperation, ResearchWorkspace
    from app.db.models.vision_knowledge import VisionKnowledgeTurn
    from app.services.vision_pilot_receipt import failure

    cases = configuration["acceptance_turns"]
    recovery = configuration.get("followup_recovery")
    if recovery is not None:
        fields = {"parent_operation_id", "failed_operation_id"}
        if (
            len(cases) != 2 or set(recovery) != fields
            or any(str(UUID(value)) != value for value in recovery.values())
            or len(set(recovery.values())) != len(fields)
        ):
            raise ValueError("follow-up recovery requires two distinct canonical historical operation IDs")

    def admit_recovery(db, existing, payload, labels):
        operation_id = payload["operation_id"]
        if len(existing) != 2 or (
            operation_id in recovery.values()
            or payload["parent_operation_id"] != recovery["parent_operation_id"]
            or cases[1] != {"question": payload["question"], "labels": list(labels)}
        ):
            raise failure(503, "AUTHORIZATION_UNAVAILABLE")
        by_id = {row.operation_id: row for row in existing}
        parent = by_id.get(recovery["parent_operation_id"])
        failed = by_id.get(recovery["failed_operation_id"])
        child = db.get(VisionKnowledgeTurn, operation_id, with_for_update=True)
        if (
            parent is None or failed is None or child is None
            or parent.local_error is not None or parent.request_payload["parent_operation_id"] is not None
            or parent.request_payload["question"] != cases[0]["question"] or parent.retrieval_source != "milvus"
            or failed.local_error != "AUTHORIZATION_UNAVAILABLE"
            or failed.request_payload["parent_operation_id"] != parent.operation_id
            or failed.request_payload["question"] != payload["question"] or failed.retrieval_source != "parent_recheck"
            or not (child.identity_sha256 == parent.identity_sha256 == failed.identity_sha256)
            or not parent.native_operation_id or not failed.native_operation_id
        ):
            raise failure(409, "INVALID_PARENT")
        parent_native = db.get(ChatOperation, parent.native_operation_id)
        failed_native = db.get(ChatOperation, failed.native_operation_id)
        if not parent_native or parent_native.state != "complete" or not failed_native or failed_native.state != "failed":
            raise failure(409, "INVALID_PARENT")

    def admit(db, workspace_id, payload, labels):
        try:
            permit = read_private(permit_path)
            allowed = permit["enabled"] is True and time.time() < float(permit["expires_at"]) and (
                permit["endpoint_sha256"] == configuration["endpoint_sha256"]
                and permit["candidate_sha256"] == configuration["candidate_sha256"]
            )
            if recovery is not None:
                allowed = allowed and permit.get("recovery_binding") == recovery
        except (OSError, KeyError, ValueError, TypeError, OverflowError):
            allowed = False
        if not allowed:
            raise failure(503, "AUTHORIZATION_UNAVAILABLE")
        db.get(ResearchWorkspace, workspace_id, with_for_update=True)
        existing = db.query(VisionKnowledgeTurn).filter_by(workspace_id=workspace_id, provider_admissions=1).all()
        if recovery is not None:
            admit_recovery(db, existing, payload, labels)
            return
        count = len(existing)
        if count >= len(cases) or cases[count] != {"question": payload["question"], "labels": list(labels)}:
            raise failure(503, "AUTHORIZATION_UNAVAILABLE")
        parent = payload["parent_operation_id"]
        if count == 0:
            if parent is not None:
                raise failure(409, "INVALID_PARENT")
        else:
            prior = existing[0]
            native = db.get(ChatOperation, prior.native_operation_id)
            if parent != prior.operation_id or prior.local_error or not native or native.state != "complete":
                raise failure(409, "INVALID_PARENT")

    return admit


def trial_generation_gate(configuration, permit_path):
    from app.services.vision_pilot_receipt import failure

    def admit(db, workspace_id, payload, labels):
        try:
            permit = read_private(permit_path)
            enabled = (
                permit["enabled"] is True
                and permit["candidate_sha256"] == configuration["candidate_sha256"]
                and permit["endpoint_sha256"] == configuration["endpoint_sha256"]
            )
        except (OSError, KeyError, TypeError, ValueError):
            enabled = False
        if not enabled:
            raise failure(503, "AUTHORIZATION_UNAVAILABLE")

    return admit


def run(config_path: Path) -> None:
    configuration = read_private(config_path)
    root = config_path.resolve().parent
    keys = read_private(root / "credentials.json")
    region, provider_url, host = endpoint(configuration, keys)
    teaching_trial = configuration["mode"] in TEACHING_TRIAL_MODES
    if teaching_trial and ({"acceptance_turns", "approved_questions", "followup_recovery"} & configuration.keys()):
        raise ValueError("teaching trial cannot reuse a case-specific acceptance window")
    schema = configuration.get("mysql_database", DB_SCHEMA)
    if schema not in (DB_SCHEMA, "medical_ai"):
        raise ValueError("unrecognized knowledge database")
    shared = schema == "medical_ai"
    ports = [configuration[name] for name in ("api_port", "mysql_port", "milvus_port", "redis_port")]
    if len(set(ports)) != len(ports) or any(
        type(port) is not int or not 1024 <= port <= 65535 or (port in RESERVED_PORTS and not (shared and i == 1 and port == 3306))
        for i, port in enumerate(ports)
    ):
        raise ValueError("use distinct dedicated loopback ports")
    api_port, mysql_port, milvus_port, redis_port = ports
    expected_uuid = str(UUID(configuration["mysql_server_uuid"]))
    restrict_network(host)
    os.environ.update(
        MYSQL_HOST="127.0.0.1", MYSQL_USER=configuration["mysql_user"], MYSQL_PASSWORD=keys["mysql"],
        MYSQL_DATABASE=schema, MYSQL_PORT=str(mysql_port), MILVUS_HOST="127.0.0.1", MILVUS_PORT=str(milvus_port),
        MILVUS_COLLECTION_NAME="v66_unused_default", MILVUS_WORKSPACE_PREFIX="v66_",
        REDIS_HOST="127.0.0.1", REDIS_PORT=str(redis_port), REDIS_DB="0", PYTHON_DOTENV_DISABLED="true",
        EMBEDDING_PROVIDER="qwen3", EMBEDDING_DEVICE="cpu", EMBEDDING_QWEN3_MODEL=configuration["embedding_path"],
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
        METRICS_STORE_BACKEND="memory", LLM_PROVIDER="qwen", QWEN_MODEL="qwen3.8-flash", DASHSCOPE_API_KEY=keys["qwen"],
        QWEN_PROTECTED_REGION=region, QWEN_PROTECTED_BASE_URL=provider_url, PROTECTED_RAG_ENABLED="true",
        WEB_CONCURRENCY="1", RERANKER_PROVIDER="keyword", RAG_HYBRID_ENABLED="false", RAG_QUERY_REWRITE_ENABLED="false",
        RAG_TOP_K="5", RAG_MIN_SCORE="0.55", UPLOAD_DIR=str(root / "uploads"),
    )
    del keys

    import uvicorn
    from pymilvus import connections
    from redis import Redis

    from app import single_worker_server
    from app.ai.llm.impl import qwen38_budget
    from app.ai.llm.protected_factory import protected_provider_configured
    from app.ai.rag.rag_service import rag_service
    from app.api.vision_knowledge import create_vision_knowledge_app
    from app.db.session import SessionLocal, engine
    from app.services.vision_knowledge import VisionKnowledge

    materials = freeze_materials(configuration)
    worker = root / "worker.lock"
    fd = os.open(worker, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    single_worker_server.lock_path = lambda: str(worker)
    os.environ["MEDICAL_RAG_LOCK_FD"] = str(fd)
    try:
        if not single_worker_server.single_worker_guard():
            raise RuntimeError("Vision Knowledge requires its dedicated single worker")
        qwen38_budget.TOKENIZER_PATH = Path(configuration["tokenizer_path"]).resolve(strict=True)
        if not protected_provider_configured():
            raise RuntimeError("protected Qwen configuration failed verification")
        with engine.connect() as db:
            target = tuple(db.exec_driver_sql("SELECT DATABASE(),@@server_uuid").one())
            revision = db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
            if target != (schema, expected_uuid) or revision != ("20261123_0032" if shared else SCHEMA_REVISION):
                raise RuntimeError("Vision Knowledge database identity or revision mismatch")
        Redis(host="127.0.0.1", port=redis_port, socket_timeout=4).ping()
        connections.connect(alias="vision-knowledge-readiness", host="127.0.0.1", port=str(milvus_port), timeout=5)
        cases = configuration.get("acceptance_turns", [])
        if configuration["mode"] == "beijing" and (len(cases) != 2 or any(
            set(case) != {"question", "labels"} for case in cases
        )):
            raise ValueError("Beijing activation requires the approved two-turn window")
        permit_path = root / "generation-permit.json"
        if configuration["mode"] == "trial-beijing":
            gate = trial_generation_gate(configuration, permit_path)
        else:
            gate = acceptance_window(configuration, permit_path) if host else None
        approved_questions = () if teaching_trial else configuration["approved_questions"]
        service = VisionKnowledge(SessionLocal, configuration["workspace_id"], materials, rag_service,
                                  approved_questions, generation_window=gate, teaching_trial=teaching_trial)
        with SessionLocal() as db:
            ws, owner = service.workspace(db)
            if len(service.available_sources(db, ws, owner)) != len(materials):
                raise RuntimeError("Vision Knowledge frozen material scope incomplete")
        app = create_vision_knowledge_app(service, root / "query-credentials.json", trust_invites=teaching_trial)
        uvicorn.run(app, host="127.0.0.1", port=api_port, workers=1, log_level="info", access_log=False)
    finally:
        os.close(fd)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("configuration", type=Path)
    run(parser.parse_args().configuration)

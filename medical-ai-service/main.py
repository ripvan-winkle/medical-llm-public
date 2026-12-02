from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from app.common.metrics_store import build_metrics_store
from app.common.middleware.observability import ObservabilityMiddleware
from app.core.config import settings
from app.core.health import probe_database_readiness
from app.common.middleware.rate_limit import RateLimitMiddleware
from app.api.v1 import auth, chat, docs, feedback, metrics, users, features, evaluations
from app.api.guest_policy import enforce_guest_policy
from app.common.middleware.guest_generation import GuestGenerationMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_runtime_security()
    readiness = probe_database_readiness()
    app.state.startup_readiness = readiness
    if settings.STARTUP_READINESS_CHECK and not (
        readiness["database"] == "ok" and readiness["schema"] == "head"
    ):
        raise RuntimeError(f"Database readiness failed: {readiness.get('detail', 'unknown error')}")
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan,
)
app.state.metrics_store = build_metrics_store(
    backend=settings.METRICS_STORE_BACKEND,
    sqlite_path=settings.METRICS_SQLITE_PATH,
    memory_capacity=settings.METRICS_MEMORY_CAPACITY,
)

# 配置CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(GuestGenerationMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(ObservabilityMiddleware, store=app.state.metrics_store)

# 注册API路由
app.include_router(features.router, prefix=settings.API_V1_STR)
app.include_router(evaluations.router, prefix=f"{settings.API_V1_STR}/evaluations")
app.include_router(auth.router, prefix=settings.API_V1_STR, tags=["认证"])
app.include_router(chat.router, dependencies=[Depends(enforce_guest_policy)], prefix=settings.API_V1_STR, tags=["聊天"])
app.include_router(docs.router, dependencies=[Depends(enforce_guest_policy)], prefix=settings.API_V1_STR, tags=["文档"])
app.include_router(feedback.router, dependencies=[Depends(enforce_guest_policy)], prefix=settings.API_V1_STR, tags=["反馈"])
app.include_router(metrics.router, dependencies=[Depends(enforce_guest_policy)], prefix=settings.API_V1_STR, tags=["观测"])
app.include_router(users.router, dependencies=[Depends(enforce_guest_policy)], prefix=settings.API_V1_STR, tags=["用户管理"])

@app.get("/")
def read_root():
    return {"message": "欢迎使用医疗AI问答系统", "status": "运行正常"}


def _check_mysql() -> dict:
    try:
        import pymysql

        connection = pymysql.connect(
            host=settings.MYSQL_HOST,
            port=settings.MYSQL_PORT,
            user=settings.MYSQL_USER,
            password=settings.MYSQL_PASSWORD,
            database=settings.MYSQL_DATABASE,
            connect_timeout=2,
            read_timeout=2,
            write_timeout=2,
        )
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        finally:
            connection.close()
        return {"status": "ok"}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}


def _check_redis() -> dict:
    try:
        import redis

        client = redis.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_DB,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        client.ping()
        return {"status": "ok"}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}


def _check_milvus() -> dict:
    alias = "health_check"
    timeout = settings.MILVUS_HEALTH_TIMEOUT_SECONDS
    try:
        from pymilvus import connections, utility

        connections.connect(
            alias=alias,
            host=settings.MILVUS_HOST,
            port=settings.MILVUS_PORT,
            timeout=timeout,
        )
        utility.list_collections(using=alias, timeout=timeout)
        return {"status": "ok"}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}
    finally:
        try:
            from pymilvus import connections

            connections.disconnect(alias)
        except Exception:
            pass


def inspect_collection_alignment(collection_name: str) -> dict:
    from app.ai.vector_store.health import inspect_default_collection_alignment

    return inspect_default_collection_alignment(
        collection_name,
        host=settings.MILVUS_HOST,
        port=settings.MILVUS_PORT,
        timeout=settings.MILVUS_HEALTH_TIMEOUT_SECONDS,
    )


@app.get("/health")
def health_check(
    check_dependencies: bool = Query(
        default=False,
        description="是否检查 MySQL、Redis、Milvus 等外部依赖"
    ),
    check_vector_store_alignment: bool = Query(
        default=False,
        description="是否检查默认 Milvus collection 是否存在且与 document_chunks 条数对齐",
    ),
):
    readiness = probe_database_readiness()
    ready = readiness["database"] == "ok" and readiness["schema"] == "head"
    response = {
        "status": "healthy" if ready else "unhealthy",
        "service": settings.PROJECT_NAME,
        "database": readiness["database"],
        "schema": readiness["schema"],
        "ai": "not_checked",
        "deprecated": "Use /health/ready for readiness checks.",
        "dependencies_checked": check_dependencies,
        "vector_store_alignment_checked": check_vector_store_alignment,
    }

    if not check_dependencies:
        from fastapi.responses import JSONResponse

        return JSONResponse(response, status_code=200 if ready else 503)

    dependencies = {
        "mysql": _check_mysql(),
        "redis": _check_redis(),
        "milvus": _check_milvus(),
    }
    response["dependencies"] = dependencies
    activity_snapshot = app.state.metrics_store.snapshot(window_minutes=5)
    activity_summary = activity_snapshot["summary"]
    response["recent_activity"] = {
        "window_minutes": activity_snapshot["window_minutes"],
        "total_requests": activity_summary["total_requests"],
        "total_errors": activity_summary["error_count"],
    }
    if any(item["status"] != "ok" for item in dependencies.values()):
        response["status"] = "degraded"
    if check_vector_store_alignment:
        try:
            alignment = inspect_collection_alignment(settings.MILVUS_COLLECTION_NAME)
        except Exception as exc:
            alignment = {
                "collection_name": settings.MILVUS_COLLECTION_NAME,
                "exists": None,
                "num_entities": None,
                "document_chunks": None,
                "aligned": False,
                "legacy_candidates": [],
                "detail": str(exc),
            }
        response["vector_store_alignment"] = alignment
        if not alignment["aligned"]:
            response["status"] = "degraded"
    return response


@app.get("/health/live")
def health_live() -> dict[str, str]:
    return {"status": "live", "service": settings.PROJECT_NAME}


@app.get("/health/ready")
def health_ready():
    from fastapi.responses import JSONResponse

    readiness = probe_database_readiness()
    ready = readiness["database"] == "ok" and readiness["schema"] == "head"
    payload = {
        "status": "ready" if ready else "not_ready",
        "service": settings.PROJECT_NAME,
        **readiness,
        "ai": "not_checked",
    }
    return JSONResponse(payload, status_code=200 if ready else 503)

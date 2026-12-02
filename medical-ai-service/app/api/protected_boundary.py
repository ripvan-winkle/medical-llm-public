"""Default-closed guard until the complete protected path is registered."""

from fastapi import HTTPException


def require_protected_boundary() -> None:
    raise HTTPException(
        status_code=503,
        detail={"code": "AUTHORIZATION_UNAVAILABLE", "message": "受保护问答暂不可用，请稍后重试。"},
    )


def require_local_ingestion() -> None:
    from app.core.config import settings

    if settings.EMBEDDING_PROVIDER.lower() not in {"qwen3", "bge"}:
        require_protected_boundary()


def require_protected_rag_read() -> None:
    from app.core.config import settings
    from app.single_worker_server import single_worker_guard

    if not settings.PROTECTED_RAG_ENABLED or not single_worker_guard():
        require_protected_boundary()


def require_protected_rag() -> None:
    from app.ai.llm.protected_factory import protected_provider_configured

    require_protected_rag_read()
    if not protected_provider_configured():
        require_protected_boundary()


def require_member_chat() -> None:
    from app.core.config import settings
    from app.services.member_chat_operations import member_error
    from app.single_worker_server import single_worker_guard

    if not settings.MEMBER_CHAT_ENABLED or not single_worker_guard():
        raise member_error("AUTHORIZATION_UNAVAILABLE")

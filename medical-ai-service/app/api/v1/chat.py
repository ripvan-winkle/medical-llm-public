from app.services.evidence_admission_service import EvidenceAdmissionError
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.protected_boundary import require_member_chat, require_protected_boundary, require_protected_rag
from app.ai.agent.medical_agent import medical_agent
from app.ai.llm import get_llm
from app.ai.rag.rag_service import rag_service
from app.db.models import User
from app.schemas.chat import ChatRequest, ChatResponse, MemberChatRequest
from app.api.v1.chat_streaming import (
    run_agent_chat_stream,
    run_ai_chat_stream,
)
from app.api.v1.chat_shared import stream_direct_llm_answer, stream_rag_answer
from app.api.v1.chat_sync import run_agent_chat, run_ai_chat
from app.api.v1.conversations import router as conversations_router

router = APIRouter()

router.include_router(conversations_router)


@router.post("/member-chat", response_model=ChatResponse, dependencies=[Depends(require_member_chat)])
async def member_chat(
    request: MemberChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.member_chat_operations import prepare_member
    from app.services.member_chat_runtime import sync_member_answer

    return await sync_member_answer(prepare_member(db, current_user.id, request))


@router.post("/member-chat/stream", dependencies=[Depends(require_member_chat)])
async def member_chat_stream(
    request: MemberChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.member_chat_operations import prepare_member
    from app.services.member_chat_runtime import MemberChatStream

    return MemberChatStream(prepare_member(db, current_user.id, request))


@router.post("/ai-chat", response_model=ChatResponse, dependencies=[Depends(require_protected_boundary)])
async def ai_chat(
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return await run_ai_chat(request, current_user, db, get_llm_fn=get_llm)
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AI服务异常: {str(e)}")


@router.post("/ai-chat/stream", dependencies=[Depends(require_protected_boundary)])
async def ai_chat_stream(
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return await run_ai_chat_stream(
        request,
        current_user,
        db,
        stream_direct_llm_answer=stream_direct_llm_answer,
    )


@router.post("/rag-chat/stream", dependencies=[Depends(require_protected_rag)])
async def rag_chat_stream(
    request: ChatRequest,
    app_request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.protected_rag_runtime import ProtectedRAGStream, prepare
    return ProtectedRAGStream(prepare(request, current_user, db), rag_service)


@router.post("/rag-chat", response_model=ChatResponse, dependencies=[Depends(require_protected_rag)])
async def rag_chat(
    request: ChatRequest,
    app_request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.protected_rag_runtime import prepare, sync_answer
    context = prepare(request, current_user, db)
    return await sync_answer(context, rag_service)


@router.post("/agent-chat/stream", dependencies=[Depends(require_protected_boundary)])
async def agent_chat_stream(
    request: ChatRequest,
    app_request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return await run_agent_chat_stream(
        request,
        current_user,
        db,
        rag_service_obj=rag_service,
        stream_rag_answer=stream_rag_answer,
        metrics_store=app_request.app.state.metrics_store,
    )


@router.post("/agent-chat", response_model=ChatResponse, dependencies=[Depends(require_protected_boundary)])
async def agent_chat(
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return await run_agent_chat(request, current_user, db, medical_agent_obj=medical_agent)
    except HTTPException:
        raise
    except EvidenceAdmissionError as e:
        raise HTTPException(status_code=409, detail="资料正在变更或不可用，请稍后重试。") from e
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent服务异常: {str(e)}")

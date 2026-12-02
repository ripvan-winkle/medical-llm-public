"""
医疗 Agent 兼容入口，直接复用既有 RAG 安全与检索链路。
"""

from app.ai.rag.rag_service import rag_service
from app.ai.rag.rag_types import RAGAnswer
from app.services.permission_service import ROLE_USER


class MedicalAgent:
    """兼容既有 Agent 入口的 RAG 门面。"""

    def __init__(self):
        self.rag_service = rag_service

    async def run(
        self,
        question: str,
        conversation_history: list[dict[str, str]] | None = None,
        user_id: int | None = None,
        team_value: str | None = None,
        role: str = ROLE_USER,
        collection: str | None = None,
        retain_for_publication: bool = False,
    ) -> RAGAnswer:
        publication = {"retain_for_publication": True} if retain_for_publication else {}
        return await self.rag_service.query(
            question,
            conversation_history=conversation_history or None,
            user_id=user_id,
            team_value=team_value,
            role=role,
            collection=collection,
            **publication,
        )

# 创建全局唯一的Agent实例
medical_agent = MedicalAgent()

__all__ = ["medical_agent"]

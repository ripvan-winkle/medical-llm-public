"""嵌入模型模块初始化。

使用懒加载创建全局 embedding 实例，避免普通服务启动时立即加载大模型。
"""

from functools import lru_cache
from app.ai.embedding.embedding_factory import EmbeddingFactory
from app.core.config import settings


@lru_cache(maxsize=1)
def get_embedding():
    """获取全局 embedding 实例，首次调用时加载模型。"""
    model_name = settings.EMBEDDING_MODEL
    if settings.EMBEDDING_PROVIDER.lower() == "qwen3":
        model_name = settings.EMBEDDING_QWEN3_MODEL
    instance = EmbeddingFactory.create_embedding(
        provider=settings.EMBEDDING_PROVIDER,
        config={
            "model_name": model_name,
            "query_instruction": settings.EMBEDDING_QUERY_INSTRUCTION,
            "dimension": settings.EMBEDDING_DIMENSION,
            "device": settings.EMBEDDING_DEVICE,
            "batch_size": settings.EMBEDDING_BATCH_SIZE,
        },
    )
    instance.provider_name = settings.EMBEDDING_PROVIDER
    instance.model_name = model_name
    return instance


def __getattr__(name: str):
    if name == "embedding":
        return get_embedding()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["get_embedding", "embedding"]

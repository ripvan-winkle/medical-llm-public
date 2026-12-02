"""向量存储模块初始化。

使用懒加载创建全局向量库实例，避免服务启动时立即连接 Milvus。
"""

from functools import lru_cache
from app.ai.vector_store.vector_store_factory import VectorStoreFactory
from app.ai.embedding import get_embedding
from app.core.config import settings


@lru_cache(maxsize=1)
def get_vector_store():
    """获取全局向量库实例，首次调用时连接 Milvus。"""
    return VectorStoreFactory.create_vector_store(
        provider="milvus",
        collection_name=settings.MILVUS_COLLECTION_NAME,
        embedding=get_embedding()
    )


def __getattr__(name: str):
    if name == "vector_store":
        return get_vector_store()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["get_vector_store", "vector_store"]

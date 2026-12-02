"""LLM模块初始化。

使用懒加载创建全局LLM实例，避免服务启动和 /health 被外部AI服务配置阻塞。
"""

from functools import lru_cache
from app.core.config import settings
from app.ai.llm.llm_factory import LLMFactory


@lru_cache(maxsize=1)
def get_llm():
    """获取全局LLM实例，首次调用时创建。"""
    instance = LLMFactory.create_llm(
        provider=settings.LLM_PROVIDER,
        config=settings.LLM_CONFIG
    )
    instance.provider_name = settings.LLM_PROVIDER
    instance.model_name = settings.LLM_CONFIG["model"]
    return instance


def __getattr__(name: str):
    if name == "llm":
        return get_llm()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["get_llm", "llm"]

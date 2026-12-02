"""Construct a single-use provider only from explicit protected settings."""
from app.ai.llm.impl.protected_deepseek import ProtectedDeepSeek
from app.ai.llm.impl.protected_qwen import ProtectedQwen, ProtectedQwenSchema, ProtectedQwenText
from app.core.config import settings


def protected_provider(*, attempt_id: str, ordinary_text: bool = False, response_schema=None):
    provider = settings.LLM_PROVIDER.lower()
    if response_schema is not None and (provider != 'qwen' or ordinary_text):
        raise ValueError('structured schema unavailable for this provider profile')
    if provider == 'qwen':
        if not settings.DASHSCOPE_API_KEY or settings.QWEN_MODEL != 'qwen3.8-flash':
            raise ValueError('protected Qwen configuration unavailable')
        qwen = ProtectedQwenSchema if response_schema is not None else ProtectedQwenText if ordinary_text else ProtectedQwen
        options = {'schema': response_schema} if response_schema is not None else {}
        return qwen(settings.DASHSCOPE_API_KEY, settings.QWEN_MODEL,
            base_url=settings.QWEN_PROTECTED_BASE_URL, region=settings.QWEN_PROTECTED_REGION,
            deadline_seconds=settings.QWEN_PROTECTED_TIMEOUT_SECONDS, attempt_id=attempt_id, **options)
    if provider == 'deepseek':
        if not settings.DEEPSEEK_API_KEY:
            raise ValueError('protected DeepSeek configuration unavailable')
        return ProtectedDeepSeek(settings.DEEPSEEK_API_KEY, settings.DEEPSEEK_MODEL,
            base_url=settings.DEEPSEEK_BASE_URL,
            deadline_seconds=min(settings.DEEPSEEK_TIMEOUT_SECONDS, 45.0), attempt_id=attempt_id)
    raise ValueError('unsupported protected provider')


def protected_provider_configured() -> bool:
    try:
        protected_provider(attempt_id='configuration-check')
        if settings.LLM_PROVIDER.lower() == 'qwen':
            from app.ai.llm.impl.qwen38_budget import _tokenizer
        else:
            from app.ai.llm.impl.deepseek_v41_budget import _tokenizer
        _tokenizer()
        return True
    except (ValueError, OSError, ImportError):
        return False

"""
DeepSeek LLM implementation.

Uses DeepSeek's OpenAI-compatible chat completions API. The client is
constructed lazily so normal app startup and health checks do not require the
OpenAI SDK unless the provider is actually used.
"""

import asyncio
import logging
from typing import Any, AsyncGenerator, Dict, List

from app.ai.core.base_llm import BaseLLM

logger = logging.getLogger(__name__)
DEFAULT_REQUEST_TIMEOUT_SECONDS = 45.0


class DeepSeekLLM(BaseLLM):
    """DeepSeek OpenAI-compatible LLM provider."""

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.deepseek.com", **kwargs: Any):
        super().__init__(api_key, model, **kwargs)
        self.base_url = base_url
        self.timeout = kwargs.get("timeout") or DEFAULT_REQUEST_TIMEOUT_SECONDS
        self.max_retries = kwargs.get("max_retries", 1)
        self._client: Any | None = None

    @property
    def client(self) -> Any:
        if self._client is None:
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise RuntimeError("openai SDK is required for DeepSeek provider. Install requirements.txt.") from exc
            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout,
                max_retries=self.max_retries,
            )
        return self._client

    def chat(self, messages: List[Dict], **kwargs: Any) -> str:
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=kwargs.get("temperature", self.temperature),
                max_tokens=kwargs.get("max_tokens", self.max_tokens),
                timeout=kwargs.get("timeout", self.timeout),
                extra_body={"thinking": {"type": "disabled"}},
            )
        except Exception:
            logger.exception("DeepSeek chat call failed")
            raise

        content = response.choices[0].message.content
        if isinstance(content, list):
            return "".join(str(part) for part in content)
        return content or ""

    async def achat(self, messages: List[Dict], **kwargs: Any) -> str:
        return await asyncio.to_thread(self.chat, messages, **kwargs)

    async def stream_chat(self, messages: List[Dict], **kwargs) -> AsyncGenerator[str, None]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, str | Exception | None]] = asyncio.Queue()

        def stream_worker() -> None:
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=kwargs.get("temperature", self.temperature),
                    max_tokens=kwargs.get("max_tokens", self.max_tokens),
                    stream=True,
                    timeout=kwargs.get("timeout", self.timeout),
                    extra_body={"thinking": {"type": "disabled"}},
                )
                for event in response:
                    choices = getattr(event, "choices", None)
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    content = getattr(delta, "content", None)
                    if content:
                        loop.call_soon_threadsafe(queue.put_nowait, ("chunk", content))
            except Exception as exc:
                logger.exception("DeepSeek streaming chat call failed")
                loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

        worker = loop.run_in_executor(None, stream_worker)
        while True:
            message_type, payload = await queue.get()
            if message_type == "chunk":
                yield str(payload)
            elif message_type == "error":
                await worker
                raise payload if isinstance(payload, Exception) else RuntimeError("DeepSeek streaming chat failed")
            else:
                await worker
                break

"""
通义千问LLM实现

基于阿里云DashScope服务的大语言模型实现。

技术要点：
1. 纯文本模型使用 dashscope.Generation 进行API调用
2. 视觉语言模型（qwen-vl-* / qwen3-vl-*）通过 OpenAI 兼容 HTTP API 调用
3. 异步调用通过 asyncio.to_thread() 包装同步调用实现
4. 支持流式输出（纯文本模型）

配置要求：
- 需要设置DASHSCOPE_API_KEY环境变量
- 支持的模型：qwen3-32b, qwen3.6-flash, qwen3.5-35b-a3b, qwen3-vl-32b-thinking, qwen-plus-2025-07-28 等

扩展规则：
- 如需添加其他LLM提供商，在ai/llm/impl/下新建实现类
- 必须继承BaseLLM抽象基类
"""

import asyncio
import json
import urllib.request
import urllib.error
from typing import List, Dict, AsyncGenerator
from dashscope import Generation
from openai import AsyncOpenAI, OpenAI
from app.ai.core.base_llm import BaseLLM
import hashlib


# VL 模型需走兼容 API（dashscope.Generation 不支持多模态端点）
VL_MODEL_KEYWORDS = ("vl-", "vision", "vl_")
COMPATIBLE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
COMPATIBLE_API_URL = f"{COMPATIBLE_BASE_URL}/chat/completions"
FLASH_MODEL = "qwen3.8-flash"


class QwenLLM(BaseLLM):
    """通义千问大模型实现"""

    def __init__(self, api_key: str, model: str, **kwargs):
        """
        初始化通义千问LLM

        参数：
        - api_key: DashScope API密钥
        - model: 模型名称（由 config.QWEN_MODEL 统一提供）
        - kwargs: 可选参数（temperature, max_tokens）

        注意：api_key会被设置为全局Generation.api_key
        """
        super().__init__(api_key, model, **kwargs)
        Generation.api_key = self.api_key

    @staticmethod
    def _is_vl_model(model: str) -> bool:
        """检测是否为视觉语言模型（需走兼容 OpenAPI 端点）。"""
        return any(kw in model.lower() for kw in VL_MODEL_KEYWORDS)

    # ------------------------------------------------------------------
    # 纯文本模型 — dashscope.Generation
    # ------------------------------------------------------------------
    def _chat_via_sdk(self, messages: List[Dict], **kwargs) -> str:
        call_kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": kwargs.get("temperature", self.temperature),
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "result_format": "message",
        }
        # qwen3 系列 thinking 模型非流式调用需显式 disable thinking
        is_thinking_model = any(kw in self.model.lower() for kw in ("thinking",))
        if not is_thinking_model and "qwen3" in self.model.lower():
            call_kwargs["enable_thinking"] = False
        response = Generation.call(**call_kwargs)
        if response.status_code != 200:
            raise Exception(f"通义千问调用失败: {response.message}")
        return response.output.choices[0].message.content

    def _stream_via_sdk(self, messages: List[Dict], loop, queue, **kwargs) -> None:
        try:
            call_kwargs = {
                "model": self.model,
                "messages": messages,
                "temperature": kwargs.get("temperature", self.temperature),
                "max_tokens": kwargs.get("max_tokens", self.max_tokens),
                "result_format": "message",
                "stream": True,
                "incremental_output": True,
            }
            is_thinking_model = any(kw in self.model.lower() for kw in ("thinking",))
            if not is_thinking_model and "qwen3" in self.model.lower():
                call_kwargs["enable_thinking"] = False
            responses = Generation.call(**call_kwargs)
            for response in responses:
                if response.status_code != 200:
                    raise Exception(f"通义千问流式调用失败: {response.message}")
                content = response.output.choices[0].message.content
                if content:
                    asyncio.run_coroutine_threadsafe(queue.put(("chunk", content)), loop)
            asyncio.run_coroutine_threadsafe(queue.put(("done", None)), loop)
        except Exception as exc:
            asyncio.run_coroutine_threadsafe(queue.put(("error", exc)), loop)

    # ------------------------------------------------------------------
    # VL 模型 — OpenAI 兼容 HTTP API
    # ------------------------------------------------------------------
    def _chat_via_compatible(self, messages: List[Dict], **kwargs) -> str:
        body = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "temperature": kwargs.get("temperature", self.temperature),
                "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            COMPATIBLE_API_URL,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read().decode("utf-8"))
            except Exception:
                detail = {}
            raise Exception(
                f"通义千问调用失败: {detail.get('message', detail.get('error', {}).get('message', str(exc)))}"
            ) from exc
        return data["choices"][0]["message"]["content"]

    # ------------------------------------------------------------------
    # 公共接口 — 按模型类型路由
    # ------------------------------------------------------------------
    def _flash_request_options(self, messages: List[Dict], **kwargs) -> dict:
        return {
            "model": self.model,
            "messages": messages,
            "temperature": kwargs.get("temperature", self.temperature),
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "timeout": kwargs.get("timeout") or 45.0,
            "extra_body": {"enable_thinking": False, "enable_search": False},
        }

    def chat(self, messages: List[Dict], **kwargs) -> str:
        if self.model == FLASH_MODEL:
            with OpenAI(api_key=self.api_key, base_url=COMPATIBLE_BASE_URL, max_retries=0) as client:
                response = client.chat.completions.create(**self._flash_request_options(messages, **kwargs))
                return response.choices[0].message.content or ""
        if self._is_vl_model(self.model):
            return self._chat_via_compatible(messages, **kwargs)
        return self._chat_via_sdk(messages, **kwargs)

    async def achat(self, messages: List[Dict], **kwargs) -> str:
        return await asyncio.to_thread(self.chat, messages, **kwargs)

    async def stream_chat(self, messages: List[Dict], **kwargs) -> AsyncGenerator[str, None]:
        if self.model == FLASH_MODEL:
            async with AsyncOpenAI(api_key=self.api_key, base_url=COMPATIBLE_BASE_URL, max_retries=0) as client:
                stream = await client.chat.completions.create(
                    **self._flash_request_options(messages, **kwargs), stream=True
                )
                async with stream:
                    async for event in stream:
                        if event.choices and event.choices[0].delta.content:
                            yield event.choices[0].delta.content
            return
        if self._is_vl_model(self.model):
            raise NotImplementedError("VL 模型暂不支持流式输出")
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, str | Exception | None]] = asyncio.Queue()
        worker = loop.run_in_executor(None, lambda: self._stream_via_sdk(messages, loop, queue, **kwargs))
        while True:
            msg_type, payload = await queue.get()
            if msg_type == "chunk":
                yield str(payload)
            elif msg_type == "error":
                await worker
                raise payload if isinstance(payload, Exception) else Exception(f"通义千问流式调用失败: {payload}")
            elif msg_type == "done":
                await worker
                break

    def _generate_cache_key(self, messages: List[Dict], kwargs: Dict) -> str:
        key_data = {
            "model": self.model,
            "messages": messages,
            "temperature": kwargs.get("temperature", self.temperature),
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
        }
        key_str = str(key_data).encode("utf-8")
        return f"llm:chat:{hashlib.sha256(key_str).hexdigest()}"

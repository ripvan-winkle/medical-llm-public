"""Single-use protected DeepSeek transport with bounded, auditable completion."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any, cast

logger = logging.getLogger('uvicorn.error')
_ALLOWED_MODELS = {'deepseek-v4-flash', 'deepseek-flash', 'DeepSeek-V4.1-Flash-1017'}
_FINISH_REASONS = {'stop', 'length', 'content_filter', 'tool_calls', 'insufficient_system_resource', 'aborted'}


class ProviderOutcomeUnknown(RuntimeError):
    pass


class ProviderOutputLimit(ProviderOutcomeUnknown):
    """A fully accounted response ended at its output limit."""


class ProviderNotAdmitted(RuntimeError):
    pass


class ProtectedOpenAITransport:
    @staticmethod
    def model_allowed(model: str) -> bool:
        return model in _ALLOWED_MODELS

    @staticmethod
    def input_budget(model: str, messages: list[dict[str, str]]) -> tuple[int, int, int, int]:
        from app.ai.llm.impl.deepseek_v41_budget import INPUT_LIMIT, OUTPUT_LIMIT, input_upper_bound

        return input_upper_bound(model, messages), INPUT_LIMIT, OUTPUT_LIMIT, OUTPUT_LIMIT

    @staticmethod
    def request_options(output_limit: int) -> dict[str, Any]:
        return {'max_tokens': output_limit, 'extra_body': {'thinking': {'type': 'disabled'}}}

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str = "https://api.deepseek.com",
        client_factory: Callable[..., Any] | None = None,
        deadline_seconds: float = 45.0,
        attempt_id: str | None = None,
    ):
        if not 0 < deadline_seconds <= 45:
            raise ValueError("invalid provider deadline")
        self.attempt_id = attempt_id or uuid.uuid4().hex
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', self.attempt_id):
            raise ValueError('invalid attempt identity')
        self._api_key, self._model, self._base_url = api_key, model, base_url
        self._factory, self._deadline = client_factory, deadline_seconds
        self._used = False
        self.outcome_unknown = False
        self.connection_closed = False
        self._deadline_at: float | None = None
        self.audit: dict[str, Any] = {
            'attempt_id': self.attempt_id, 'requested_model': model if self.model_allowed(model) else 'unsupported',
            'response_model': None, 'response_id_sha256': None, 'prompt_tokens': None,
            'completion_tokens': None, 'total_tokens': None, 'input_upper_bound': None,
            'output_limit': None, 'finish_reason': None, 'done_seen': False,
            'request_count': 0, 'response_count': 0, 'http_status': None, 'event_count': 0,
            'reconciled': False, 'outcome': 'not_admitted', 'reason': None,
        }

    def remaining_seconds(self) -> float:
        if self._deadline_at is None:
            return 0.0
        return max(0.0, self._deadline_at - asyncio.get_running_loop().time())

    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        before_start: Callable[[], bool] | None = None,
    ) -> AsyncIterator[str]:
        if self._used:
            raise RuntimeError("protected provider attempt already used")
        self._used = True
        from app.ai.llm.impl.deepseek_v41_budget import InputBudgetUnavailable

        client = response = None
        try:
            try:
                upper, input_limit, output_limit, output_usage_cap = self.input_budget(self._model, messages)
                self.audit['input_upper_bound'], self.audit['output_limit'] = upper, output_limit
                self.audit['output_usage_cap'] = output_usage_cap
                if upper > input_limit:
                    raise InputBudgetUnavailable('input exceeds protected budget')
            except InputBudgetUnavailable:
                self.audit['reason'] = 'input_budget'
                raise ProviderNotAdmitted('protected input budget unavailable') from None
            if self._factory is None:
                import httpx
                import openai
                from openai import AsyncOpenAI

                if openai.__version__ != '2.54.0':
                    self.audit['reason'] = 'sdk_version'
                    raise ProviderNotAdmitted('unsupported protected SDK version')
                http = httpx.AsyncClient(trust_env=False, follow_redirects=False,
                    transport=httpx.AsyncHTTPTransport(retries=0))
                factory, extra = AsyncOpenAI, {'http_client': http}
            else:
                factory, extra = self._factory, {}
            client = factory(api_key=self._api_key, base_url=self._base_url,
                             timeout=self._deadline, max_retries=0, **extra)
            self._deadline_at = asyncio.get_running_loop().time() + self._deadline

            async def start():
                try:
                    admitted = before_start is not None and before_start() is True
                except Exception:
                    admitted = False
                if not admitted:
                    self.audit['reason'] = 'permit_denied'
                    raise ProviderNotAdmitted('protected provider has no current permit')
                self.outcome_unknown = True
                self.audit['outcome'], self.audit['request_count'] = 'unknown', 1
                return await client.chat.completions.create(
                    model=self._model, messages=messages, stream=True,
                    stream_options={'include_usage': True}, timeout=self._deadline,
                    **self.request_options(output_limit),
                )

            response = await asyncio.wait_for(start(), timeout=self.remaining_seconds())
            self.audit['response_count'] = 1
            status = getattr(getattr(response, 'response', None), 'status_code', None)
            if type(status) is int and 100 <= status <= 599:
                self.audit['http_status'] = status
            # OpenAI SDK 2.54.0's typed iterator consumes [DONE] silently. Its SSE
            # event iterator lets us distinguish that marker from bare transport EOF.
            iterator = response._iter_events()
            response_id = None
            usage = None
            finish = None
            while True:
                remaining = self.remaining_seconds()
                if remaining <= 0:
                    raise TimeoutError('provider deadline')
                try:
                    event = await asyncio.wait_for(iterator.__anext__(), timeout=remaining)
                except StopAsyncIteration:
                    self.audit['reason'] = 'eof_before_done'
                    raise ProviderOutcomeUnknown('provider ended before done marker') from None
                if event.data == '[DONE]':
                    self.audit['done_seen'] = True
                    if finish != 'stop' or usage is None or response_id is None:
                        self.audit['reason'] = ('missing_finish' if finish is None else 'finish_not_stop'
                                                if finish != 'stop' else 'missing_usage' if usage is None
                                                else 'missing_identity')
                        if finish == 'length' and usage is not None and response_id is not None:
                            raise ProviderOutputLimit('provider reached its output limit')
                        raise ProviderOutcomeUnknown('provider completion not reconciled')
                    self.audit['reconciled'], self.audit['outcome'] = True, 'complete'
                    self.audit['reason'] = 'complete'
                    self.outcome_unknown = False
                    break
                chunk = json.loads(event.data)
                if not isinstance(chunk, dict) or chunk.get('error'):
                    raise ProviderOutcomeUnknown('provider returned an invalid event')
                self.audit['event_count'] += 1
                identifier, model = chunk.get('id'), chunk.get('model')
                if not isinstance(identifier, str) or not 0 < len(identifier) <= 256:
                    raise ProviderOutcomeUnknown('provider response identity unavailable')
                if response_id is None:
                    response_id = identifier
                    self.audit['response_id_sha256'] = hashlib.sha256(identifier.encode()).hexdigest()
                if response_id != identifier or not isinstance(model, str) or not self.model_allowed(model):
                    self.audit['reason'] = 'identity_or_model_mismatch'
                    raise ProviderOutcomeUnknown('provider identity mismatch')
                if self.audit['response_model'] not in (None, model):
                    raise ProviderOutcomeUnknown('provider model changed')
                self.audit['response_model'] = model
                values = chunk.get('usage')
                if values is not None:
                    if not isinstance(values, dict):
                        raise ProviderOutcomeUnknown('invalid provider usage')
                    raw_numbers = tuple(values.get(k) for k in ('prompt_tokens', 'completion_tokens', 'total_tokens'))
                    if any(type(x) is not int or x < 0 or x > 1_000_000_000 for x in raw_numbers):
                        raise ProviderOutcomeUnknown('invalid provider usage')
                    numbers = cast(tuple[int, int, int], raw_numbers)
                    self.audit['prompt_tokens'], self.audit['completion_tokens'], self.audit['total_tokens'] = numbers
                    if (numbers[0] + numbers[1] != numbers[2]
                        or numbers[0] > upper or numbers[1] > output_usage_cap
                        or (usage is not None and usage != numbers)):
                        self.audit['reason'] = 'usage_out_of_budget'
                        raise ProviderOutcomeUnknown('provider usage outside budget')
                    usage = numbers
                choices = chunk.get('choices')
                if not isinstance(choices, list) or len(choices) > 1:
                    raise ProviderOutcomeUnknown('invalid provider choices')
                if choices:
                    choice = choices[0]
                    if not isinstance(choice, dict) or choice.get('index') != 0 or not isinstance(choice.get('delta'), dict):
                        raise ProviderOutcomeUnknown('invalid provider choice')
                    content = choice['delta'].get('content')
                    if choice['delta'].get('tool_calls') or choice['delta'].get('function_call') or choice['delta'].get('reasoning_content'):
                        raise ProviderOutcomeUnknown('unexpected provider output type')
                    if content is not None and not isinstance(content, str):
                        raise ProviderOutcomeUnknown('invalid provider content')
                    if finish is not None and content:
                        raise ProviderOutcomeUnknown('content after provider finish')
                    reason = choice.get('finish_reason')
                    if reason is not None:
                        if finish is not None or reason not in _FINISH_REASONS:
                            raise ProviderOutcomeUnknown('invalid provider finish')
                        finish = reason
                        self.audit['finish_reason'] = reason
                    if content:
                        yield content
        except asyncio.CancelledError:
            self.audit['outcome'] = 'cancelled' if self.audit['request_count'] else 'not_admitted'
            self.audit['reason'] = 'cancelled'
            raise
        except (ProviderNotAdmitted, ProviderOutputLimit):
            raise
        except TimeoutError:
            self.audit['reason'] = 'timeout'
            raise ProviderOutcomeUnknown('protected provider outcome unknown') from None
        except Exception as exc:
            import httpx
            import openai

            status = getattr(exc, 'status_code', None)
            if type(status) is int and 100 <= status <= 599 and getattr(exc, 'response', None) is not None:
                self.audit['response_count'], self.audit['http_status'] = 1, status
                self.audit['reason'] = 'upstream_http_error'
            elif isinstance(exc, (httpx.TimeoutException, openai.APITimeoutError)):
                self.audit['reason'] = 'timeout'
            if self.audit['reason'] is None:
                self.audit['reason'] = 'transport_or_invalid_event'
            raise ProviderOutcomeUnknown('protected provider outcome unknown') from None
        finally:
            try:
                try:
                    if response is not None:
                        await asyncio.wait_for(response.close(), timeout=1)
                finally:
                    if client is not None:
                        await asyncio.wait_for(client.close(), timeout=1)
                self.connection_closed = True
            except asyncio.CancelledError:
                self.connection_closed = False
                raise
            except Exception:
                self.connection_closed = False
            finally:
                logger.info('protected_provider_audit %s', json.dumps(self.audit, sort_keys=True))


class ProtectedDeepSeek(ProtectedOpenAITransport):
    """DeepSeek's protected protocol on the shared transport."""

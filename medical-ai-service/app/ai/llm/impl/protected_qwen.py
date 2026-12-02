"""Guarded qwen3.8-flash transport; region and endpoint must be explicit."""
import json
from urllib.parse import urlsplit

from app.ai.llm.impl.protected_deepseek import ProtectedOpenAITransport
from app.ai.llm.impl.qwen38_budget import INPUT_LIMIT, OUTPUT_LIMIT, OUTPUT_USAGE_CAP, input_upper_bound

_REGION_HOSTS = {
    'cn-beijing': 'cn-beijing.maas.aliyuncs.com',
    'ap-southeast-1': 'ap-southeast-1.maas.aliyuncs.com',
    'eu-central-1': 'eu-central-1.maas.aliyuncs.com',
    'ap-northeast-1': 'ap-northeast-1.maas.aliyuncs.com',
    'cn-hongkong': 'cn-hongkong.maas.aliyuncs.com',
}


def _endpoint_allowed(base_url: str, region: str, api_key: str) -> bool:
    import re

    u = urlsplit(base_url)
    if u.username or u.password or u.query or u.fragment or u.path.rstrip('/') != '/compatible-mode/v1':
        return False
    if region == 'loopback':
        return u.scheme == 'http' and u.hostname == '127.0.0.1' and api_key == 'synthetic-qwen-s2' and u.port is not None
    if region not in _REGION_HOSTS or u.scheme != 'https' or u.port not in (None, 443):
        return False
    host = u.hostname or ''
    if region == 'cn-beijing' and host == 'dashscope.aliyuncs.com':
        return True
    if region == 'ap-southeast-1' and host == 'dashscope-intl.aliyuncs.com':
        return True
    suffix = '.' + _REGION_HOSTS[region]
    return host.endswith(suffix) and bool(re.fullmatch(r'[a-z0-9-]{1,63}', host[:-len(suffix)]))


class ProtectedQwen(ProtectedOpenAITransport):
    def __init__(self, api_key: str, model: str, *, region: str, base_url: str, **kwargs):
        if not _endpoint_allowed(base_url, region, api_key):
            raise ValueError('Qwen endpoint or region is not confirmed')
        super().__init__(api_key, model, base_url=base_url, **kwargs)

    @staticmethod
    def model_allowed(model: str) -> bool:
        return model == 'qwen3.8-flash'

    @staticmethod
    def input_budget(model, messages):
        return input_upper_bound(model, messages), INPUT_LIMIT, OUTPUT_LIMIT, OUTPUT_USAGE_CAP

    @staticmethod
    def request_options(output_limit):
        return {'max_completion_tokens': output_limit,
                'response_format': {'type': 'json_object'},
                'extra_body': {'enable_thinking': False, 'enable_search': False}}


class ProtectedQwenSchema(ProtectedQwen):
    def __init__(self, *args, schema, **kwargs):
        self._response_format = {
            'type': 'json_schema',
            'json_schema': {'name': 'grounded_answer', 'strict': True, 'schema': schema},
        }
        self._schema_bytes = len(json.dumps(self._response_format, ensure_ascii=False, separators=(',', ':')).encode())
        super().__init__(*args, **kwargs)

    def input_budget(self, model, messages):
        upper, input_limit, output_limit, output_cap = super().input_budget(model, messages)
        return upper + self._schema_bytes, input_limit, output_limit, output_cap

    def request_options(self, output_limit):
        return {**super().request_options(output_limit), 'response_format': self._response_format}


class ProtectedQwenText(ProtectedQwen):
    @staticmethod
    def input_budget(model, messages):
        text_output_limit = 1536
        return (input_upper_bound(model, messages), INPUT_LIMIT, text_output_limit,
                text_output_limit + (OUTPUT_USAGE_CAP - OUTPUT_LIMIT))

    @staticmethod
    def request_options(output_limit):
        options = ProtectedQwen.request_options(output_limit)
        options.pop("response_format")
        return options

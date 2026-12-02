"""Fail-closed local input bound for the pinned DeepSeek V4.1 tokenizer."""
from functools import lru_cache
import hashlib
from pathlib import Path

TOKENIZER_SHA256 = 'c90dfa01249db1be4245780a052ede752e1361c612ac6d08e2bdada7d599476b'
TOKENIZER_PATH = Path(__file__).resolve().parents[5] / 'data/models/deepseek-v41-tokenizer/tokenizer.json'
INPUT_LIMIT = 8192
OUTPUT_LIMIT = 4096


class InputBudgetUnavailable(ValueError):
    pass


@lru_cache(maxsize=1)
def _tokenizer():
    from tokenizers import Tokenizer

    try:
        data = TOKENIZER_PATH.read_bytes()
        if hashlib.sha256(data).hexdigest() != TOKENIZER_SHA256:
            raise InputBudgetUnavailable('tokenizer integrity check failed')
        return Tokenizer.from_str(data.decode('utf-8'))
    except (OSError, UnicodeError, ValueError) as exc:
        raise InputBudgetUnavailable('tokenizer unavailable') from exc


def input_upper_bound(model: str, messages: list[dict[str, str]]) -> int:
    if model not in {'deepseek-v4-flash', 'deepseek-flash'} or not messages:
        raise InputBudgetUnavailable('unsupported model or messages')
    if any(set(m) != {'role', 'content'} or m['role'] not in {'system', 'user', 'assistant'}
           or not isinstance(m['content'], str) for m in messages):
        raise InputBudgetUnavailable('unsupported message shape')
    if messages[-1]['role'] != 'user':
        raise InputBudgetUnavailable('unsupported role sequence')
    # ByteLevel BPE emits at most one ordinary token per UTF-8 byte. The 64
    # bytes per message and 512 overall reserve cover the published text-only
    # V4.1 role framing, generation header and literal special-token escaping.
    content_bytes = sum(len(m['content'].encode('utf-8')) for m in messages)
    upper = content_bytes + 64 * len(messages) + 512
    tokenizer = _tokenizer()
    # This model-specific count is a lower comparison; the larger byte-level
    # bound remains the admission decision even for special-token literals.
    observed = sum(len(tokenizer.encode(m['content'], add_special_tokens=False).ids) for m in messages)
    if observed > upper:
        raise InputBudgetUnavailable('tokenizer bound inconsistent')
    return upper

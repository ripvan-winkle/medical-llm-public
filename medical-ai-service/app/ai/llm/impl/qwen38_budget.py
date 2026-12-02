"""Conservative local bound using the pinned Qwen3.8 Flash-Next tokenizer."""
from functools import lru_cache
import hashlib
from pathlib import Path
import unicodedata

from app.ai.llm.impl.deepseek_v41_budget import InputBudgetUnavailable

TOKENIZER_SHA256 = '0997f410c57a1f4e53b09e4be8f4a172d90edd9564368fb0847030937229b9f3'
TOKENIZER_PATH = Path(__file__).resolve().parents[5] / 'data/models/qwen38-tokenizer/tokenizer.json'
INPUT_LIMIT = 8192
OUTPUT_LIMIT = 512
OUTPUT_USAGE_CAP = 522


@lru_cache(maxsize=1)
def _tokenizer():
    from tokenizers import Tokenizer

    try:
        data = TOKENIZER_PATH.read_bytes()
        if hashlib.sha256(data).hexdigest() != TOKENIZER_SHA256:
            raise InputBudgetUnavailable('Qwen tokenizer integrity check failed')
        return Tokenizer.from_str(data.decode('utf-8'))
    except (OSError, UnicodeError, ValueError) as exc:
        raise InputBudgetUnavailable('Qwen tokenizer unavailable') from exc


def input_upper_bound(model: str, messages: list[dict[str, str]]) -> int:
    if model != 'qwen3.8-flash' or not messages:
        raise InputBudgetUnavailable('unsupported Qwen model or messages')
    if any(set(m) != {'role', 'content'} or m['role'] not in {'system', 'user', 'assistant'}
           or not isinstance(m['content'], str) for m in messages) or messages[-1]['role'] != 'user':
        raise InputBudgetUnavailable('unsupported Qwen message shape')
    # Qwen3.8 Flash-Next uses NFC followed by ByteLevel BPE. Reserve framing
    # separately; hosted Flash's extra server wrapping still requires usage audit.
    content_bytes = sum(len(unicodedata.normalize('NFC', m['content']).encode('utf-8')) for m in messages)
    upper = content_bytes + 128 * len(messages) + 1024
    observed = sum(len(_tokenizer().encode(m['content'], add_special_tokens=False).ids) for m in messages)
    if observed > upper:
        raise InputBudgetUnavailable('Qwen tokenizer bound inconsistent')
    return upper

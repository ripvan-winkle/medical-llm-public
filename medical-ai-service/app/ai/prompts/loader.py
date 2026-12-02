from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.core.config import settings


def _prompt_base_dir() -> Path:
    return Path(settings.PROMPT_CONFIG_DIR)


@lru_cache(maxsize=None)
def load_prompt(name: str) -> str:
    prompt_path = _prompt_base_dir() / f"{name}.json"
    if not prompt_path.exists():
        raise RuntimeError(f"Prompt file not found: {prompt_path}")

    try:
        payload = json.loads(prompt_path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover - defensive guard
        raise RuntimeError(f"Failed to load prompt file {prompt_path}: {exc}") from exc

    system_prompt = payload.get("system_prompt")
    if not isinstance(system_prompt, str) or not system_prompt.strip():
        raise RuntimeError(
            f"Prompt file {prompt_path} must contain a non-empty string field: system_prompt"
        )
    return system_prompt

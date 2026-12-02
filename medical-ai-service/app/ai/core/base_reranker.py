from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseReranker(ABC):
    @abstractmethod
    def rerank(self, query: str, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return documents ordered by descending rerank_score."""


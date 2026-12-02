"""Remote HTTP embedding client for lightweight deployments."""

from __future__ import annotations

import json
from typing import List
from urllib import request

from app.ai.core.base_embedding import BaseEmbedding


class RemoteHTTPEmbedding(BaseEmbedding):
    """Embedding implementation backed by a private HTTP service."""

    def __init__(self, endpoint: str, timeout: float = 30.0):
        if not endpoint:
            raise ValueError("Remote embedding endpoint is required")
        self.endpoint = endpoint.rstrip("/")
        self.timeout = timeout

    def _embed(self, texts: List[str], *, is_query: bool) -> List[List[float]]:
        if not texts:
            return []

        payload = json.dumps({"texts": texts, "is_query": is_query}).encode("utf-8")
        req = request.Request(
            f"{self.endpoint}/embed",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with request.urlopen(req, timeout=self.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))

        vectors = data.get("vectors")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ValueError("Remote embedding service returned invalid vectors")
        return vectors

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return self._embed(texts, is_query=False)

    def embed_query(self, text: str) -> List[float]:
        return self._embed([text], is_query=True)[0]

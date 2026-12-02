from __future__ import annotations

from typing import Any

from sentence_transformers import SentenceTransformer

from app.ai.core.base_embedding import BaseEmbedding


class Qwen3Embedding(BaseEmbedding):
    def __init__(
        self,
        model_name: str = "Qwen/Qwen3-Embedding-0.6B",
        query_instruction: str = (
            "Given a Chinese or English biomedical research question, retrieve relevant passages from biomedical papers that answer the question."
        ),
        dimension: int = 1024,
        device: str = "cpu",
        batch_size: int = 1,
        *,
        model: Any | None = None,
    ):
        self.model = model or SentenceTransformer(model_name, device=device)
        self.query_prompt = f"Instruct: {query_instruction.strip()}\nQuery: "
        self.dimension = dimension
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        self.batch_size = batch_size

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("document text must not be empty")
        vectors = self.model.encode(texts, batch_size=self.batch_size, normalize_embeddings=True).tolist()
        return self._validate_vectors(vectors, expected_count=len(texts))

    def embed_query(self, text: str) -> list[float]:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("query text must not be empty")
        vectors = self.model.encode(
            [text.strip()],
            prompt=self.query_prompt,
            normalize_embeddings=True,
        ).tolist()
        return self._validate_vectors(vectors, expected_count=1)[0]

    def _validate_vectors(
        self,
        vectors: list[list[float]],
        *,
        expected_count: int,
    ) -> list[list[float]]:
        if len(vectors) != expected_count:
            raise RuntimeError(
                f"embedding count mismatch: expected {expected_count}, got {len(vectors)}"
            )
        if any(len(vector) != self.dimension for vector in vectors):
            raise RuntimeError(f"Qwen3 embedding dimension must be {self.dimension}")
        return vectors

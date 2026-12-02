from __future__ import annotations

from typing import Any

from app.ai.core.base_reranker import BaseReranker
from app.core.config import settings


class Qwen3Reranker(BaseReranker):
    def __init__(
        self,
        model_name: str | None = None,
        judge_prompt: str | None = None,
        instruction: str | None = None,
        device: str | None = None,
        max_length: int | None = None,
    ) -> None:
        from sentence_transformers import CrossEncoder

        self.judge_prompt = judge_prompt or settings.RERANKER_JUDGE_PROMPT
        self.instruction = instruction or settings.RERANKER_INSTRUCTION
        self.max_length = max_length or settings.RERANKER_MAX_LENGTH
        self.model = CrossEncoder(
            model_name or settings.RERANKER_QWEN3_MODEL,
            device=device or settings.RERANKER_DEVICE,
            max_length=self.max_length,
        )

    def format_query(self, query: str) -> str:
        prefix = (
            f"<|im_start|>system\n{self.judge_prompt}<|im_end|>\n<|im_start|>user\n"
        )
        return f"{prefix}<Instruct>: {self.instruction}\n<Query>: {query}\n"

    def format_document(self, document: str) -> str:
        suffix = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
        return f"<Document>: {document}{suffix}"

    def format_pair(self, query: str, document: str) -> tuple[str, str]:
        """Reserve the template tail when constraining a model input pair."""
        formatted_query = self.format_query(query)
        tokenizer = getattr(self.model, "tokenizer", None)
        if tokenizer is None:
            return formatted_query, self.format_document(document)

        document_tokens = tokenizer.encode(document, add_special_tokens=False)
        low, high = 0, len(document_tokens)
        while low < high:
            midpoint = (low + high + 1) // 2
            candidate = tokenizer.decode(
                document_tokens[:midpoint],
                skip_special_tokens=False,
                clean_up_tokenization_spaces=False,
            )
            input_ids = tokenizer(
                formatted_query,
                self.format_document(candidate),
                add_special_tokens=True,
                truncation=False,
            )["input_ids"]
            if len(input_ids) <= self.max_length:
                low = midpoint
            else:
                high = midpoint - 1

        truncated_document = tokenizer.decode(
            document_tokens[:low],
            skip_special_tokens=False,
            clean_up_tokenization_spaces=False,
        )
        return formatted_query, self.format_document(truncated_document)

    def rerank(self, query: str, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not documents:
            return []
        pairs = [
            self.format_pair(query, doc.get("content") or "")
            for doc in documents
        ]
        scores = self.model.predict(pairs)
        ranked = [{**doc, "rerank_score": float(score)} for doc, score in zip(documents, scores)]
        return sorted(ranked, key=lambda item: item["rerank_score"], reverse=True)

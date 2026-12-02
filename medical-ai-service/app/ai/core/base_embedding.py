from abc import ABC, abstractmethod
from typing import List

class BaseEmbedding(ABC):
    """嵌入模型抽象基类"""
    
    @abstractmethod
    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """嵌入多个文档"""
        pass

    @abstractmethod
    def embed_query(self, text: str) -> List[float]:
        """嵌入单个查询"""
        pass

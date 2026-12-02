from abc import ABC, abstractmethod
from typing import List, Dict, Optional

class BaseVectorStore(ABC):
    """向量数据库抽象基类"""
    
    @abstractmethod
    def __init__(self, collection_name: str, embedding):
        """初始化向量数据库"""
        self.collection_name = collection_name
        self.embedding = embedding

    @abstractmethod
    def add_documents(self, documents: List[Dict]) -> List[str]:
        """添加文档到向量数据库"""
        pass

    @abstractmethod
    def similarity_search(self, query: str, top_k: int = 5, filter_expr: Optional[str] = None) -> List[Dict]:
        """相似度检索"""
        pass

    def delete_by_ids(self, ids: list[str]) -> bool:
        """按向量 ID 删除文档"""
        raise NotImplementedError("Vector store does not support delete_by_ids")

    def list_ids_by_metadata(self, metadata: dict[str, str]) -> list[str]:
        """Return vector IDs whose metadata contains all supplied key/value pairs."""
        raise NotImplementedError("Vector store does not support metadata lookup")

    def upsert_metadata(self, vector_id: str, metadata: dict) -> bool:
        """更新单条向量元数据"""
        raise NotImplementedError("Vector store does not support upsert_metadata")

    def bulk_upsert_metadata(self, metadata_by_id: dict[str, dict]) -> int:
        """批量更新多条向量元数据，返回成功更新数"""
        raise NotImplementedError("Vector store does not support bulk_upsert_metadata")

    def get_all_documents(self, limit: int = 10000) -> List[Dict]:
        """获取向量库文档，用于构建本地稀疏检索索引"""
        raise NotImplementedError("Vector store does not support get_all_documents")

    def get_documents_by_ids(self, ids: list[str]) -> List[Dict]:
        raise NotImplementedError("Vector store does not support ID lookup")

    def upsert_documents_with_ids(self, documents: List[Dict], ids: list[str]) -> List[str]:
        raise NotImplementedError("Vector store does not support idempotent writes")

    @abstractmethod
    def delete_collection(self) -> bool:
        """删除集合"""
        pass

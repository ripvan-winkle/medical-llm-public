"""
向量存储工厂类

根据配置创建对应的向量数据库实例。

扩展规则：
1. 在ai/vector_store/impl/下添加新的向量数据库实现类
2. 在create_vector_store方法中添加新的provider分支
3. 实现类必须继承BaseVectorStore抽象基类

支持的提供商：
- milvus: Milvus向量数据库（已实现）
- pinecone: Pinecone（待实现）
- chroma: Chroma（待实现）
"""

from typing import Any
from app.ai.core.base_vector_store import BaseVectorStore


class VectorStoreFactory:
    """向量数据库工厂类"""
    
    @staticmethod
    def create_vector_store(
        provider: str, collection_name: str, embedding: Any, config: dict[str, Any] | None = None
    ) -> BaseVectorStore:
        """
        创建向量数据库实例
        
        参数：
        - provider: 向量数据库提供商，支持 milvus
        - collection_name: 集合名称
        - embedding: 嵌入模型实例
        - config: 配置字典（可选）
        
        返回：
        - BaseVectorStore: 创建的向量数据库实例
        
        异常：
        - ValueError: 如果provider不支持
        
        配置示例：
        {
            "host": "localhost",
            "port": 19530
        }
        
        注意：
        - 如果未指定config，使用settings中的配置
        """
        if provider.lower() == "milvus":
            from app.ai.vector_store.impl.milvus_store import MilvusStore

            return MilvusStore(collection_name=collection_name, embedding=embedding)
        else:
            raise ValueError(f"不支持的向量数据库提供商: {provider}")

"""
嵌入模型工厂类

根据配置创建对应的嵌入模型实例。

扩展规则：
1. 在ai/embedding/impl/下添加新的嵌入模型实现类
2. 在create_embedding方法中添加新的provider分支
3. 实现类必须继承BaseEmbedding抽象基类

支持的提供商：
- bge: BGE中文模型（已实现）
- remote: 远程 HTTP Embedding 服务（已实现）
- openai: OpenAI Embedding（待实现）
"""

from typing import Dict
from app.ai.core.base_embedding import BaseEmbedding
from app.core.config import settings


class EmbeddingFactory:
    """嵌入模型工厂类"""
    
    @staticmethod
    def create_embedding(provider: str, config: Dict) -> BaseEmbedding:
        """
        创建嵌入模型实例
        
        参数：
        - provider: 嵌入模型提供商，支持 bge
        - config: 配置字典，包含 model_name 等
        
        返回：
        - BaseEmbedding: 创建的嵌入模型实例
        
        异常：
        - ValueError: 如果provider不支持
        
        配置示例：
        {
            "model_name": "/path/to/local/model"  # 本地模型路径或HuggingFace模型名
        }
        
        默认行为：
        - 如果未指定model_name，使用settings.EMBEDDING_MODEL配置
        """
        if provider.lower() == "bge":
            from app.ai.embedding.impl.bge_embedding import BGEEmbedding

            return BGEEmbedding(model_name=config.get("model_name", settings.EMBEDDING_MODEL))
        elif provider.lower() == "qwen3":
            from app.ai.embedding.impl.qwen3_embedding import Qwen3Embedding

            return Qwen3Embedding(
                model_name=config.get("model_name", settings.EMBEDDING_QWEN3_MODEL),
                query_instruction=config.get(
                    "query_instruction", settings.EMBEDDING_QUERY_INSTRUCTION
                ),
                dimension=config.get("dimension", settings.EMBEDDING_DIMENSION),
                device=config.get("device", settings.EMBEDDING_DEVICE),
                batch_size=config.get("batch_size", settings.EMBEDDING_BATCH_SIZE),
            )
        elif provider.lower() == "remote":
            from app.ai.embedding.impl.remote_http_embedding import RemoteHTTPEmbedding

            return RemoteHTTPEmbedding(
                endpoint=config.get("endpoint", settings.EMBEDDING_ENDPOINT),
                timeout=config.get("timeout", settings.EMBEDDING_TIMEOUT),
            )
        else:
            raise ValueError(f"不支持的嵌入模型提供商: {provider}")

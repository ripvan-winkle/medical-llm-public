"""
BGE中文嵌入模型实现

基于Sentence-Transformers的BGE模型实现。

技术要点：
1. 使用sentence_transformers.SentenceTransformer加载模型
2. 默认使用BAAI/bge-large-zh-v1.5模型
3. 支持本地模型路径加载（避免网络下载）

配置要求：
- 通过EMBEDDING_MODEL环境变量指定模型路径或名称
- 本地模型路径格式：/path/to/model/directory

扩展规则：
- 如需添加其他嵌入模型，在ai/embedding/impl/下新建实现类
- 必须继承BaseEmbedding抽象基类
"""

from typing import List
from sentence_transformers import SentenceTransformer
from app.ai.core.base_embedding import BaseEmbedding


class BGEEmbedding(BaseEmbedding):
    """BGE中文嵌入模型实现"""

    def __init__(self, model_name: str = "BAAI/bge-large-zh-v1.5"):
        """
        初始化BGE嵌入模型
        
        参数：
        - model_name: 模型名称或本地路径
        
        注意：
        - 如果model_name是本地路径，模型会从本地加载
        - 如果是模型名称，会从HuggingFace下载
        """
        self.model = SentenceTransformer(model_name)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """
        嵌入多个文档
        
        参数：
        - texts: 文本列表
        
        返回：
        - List[List[float]]: 每个文本对应的向量表示
        
        处理：
        - 对向量进行归一化处理（normalize_embeddings=True）
        - 返回Python列表格式
        """
        return self.model.encode(texts, normalize_embeddings=True).tolist()

    def embed_query(self, text: str) -> List[float]:
        """
        嵌入单个查询文本
        
        参数：
        - text: 查询文本
        
        返回：
        - List[float]: 查询文本的向量表示
        
        处理：
        - 对向量进行归一化处理（与文档向量保持一致）
        - 返回Python列表格式
        """
        return self.model.encode(text, normalize_embeddings=True).tolist()

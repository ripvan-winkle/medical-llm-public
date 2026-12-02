"""
Milvus向量数据库实现

基于PyMilvus的向量数据库实现。

技术要点：
1. 使用pymilvus进行Milvus交互
2. 支持集合创建、文档添加、相似度检索
3. 使用IVF_FLAT索引提高检索性能

配置要求：
- 通过MILVUS_HOST和MILVUS_PORT环境变量配置连接

数据结构：
- id: 文档唯一标识（VARCHAR，主键）
- content: 文档内容（VARCHAR）
- metadata: 文档元数据（JSON）
- embedding: 文档向量（FLOAT_VECTOR，1024维）

扩展规则：
- 如需添加其他向量数据库，在ai/vector_store/impl/下新建实现类
- 必须继承BaseVectorStore抽象基类
"""

import json
from typing import List, Dict
from pymilvus import connections, Collection, FieldSchema, CollectionSchema, DataType, utility
from app.ai.core.base_vector_store import BaseVectorStore
from app.core.config import settings


class MilvusStore(BaseVectorStore):
    """Milvus向量数据库实现"""
    
    def __init__(self, collection_name: str, embedding, *, create_if_missing: bool = True):
        """
        初始化Milvus向量存储
        
        参数：
        - collection_name: 集合名称
        - embedding: 嵌入模型实例
        
        初始化流程：
        1. 建立Milvus连接
        2. 创建集合（如果不存在）
        3. 加载集合并准备使用
        """
        super().__init__(collection_name, embedding)
        
        # 连接Milvus服务器
        connections.connect(
            host=settings.MILVUS_HOST,
            port=settings.MILVUS_PORT
        )
        
        # 创建集合（如果不存在）
        if create_if_missing:
            self._create_collection()
        elif not utility.has_collection(collection_name, timeout=settings.MILVUS_HEALTH_TIMEOUT_SECONDS):
            raise LookupError("Vector collection does not exist")
        
        # 加载集合到内存
        self.collection = Collection(collection_name)
        if not create_if_missing:
            vector_field = next((field for field in self.collection.schema.fields if field.name == "embedding"), None)
            if vector_field is None or vector_field.params.get("dim") != settings.EMBEDDING_DIMENSION:
                raise ValueError("Vector schema is incompatible")
        self.collection.load(timeout=settings.MILVUS_LOAD_TIMEOUT_SECONDS)

    def _create_collection(self):
        """
        创建集合（内部方法）
        
        如果集合已存在则跳过创建。
        
        字段定义：
        - id: VARCHAR(100)，主键
        - content: VARCHAR(65535)，文档内容
        - metadata: JSON，文档元数据
        - embedding: FLOAT_VECTOR(1024)，文档向量
        
        索引配置：
        - 索引类型：IVF_FLAT
        - 度量类型：COSINE
        - nlist: 1024
        """
        if utility.has_collection(self.collection_name):
            return
        
        # 定义字段
        fields = [
            FieldSchema(name="id", dtype=DataType.VARCHAR, is_primary=True, max_length=100),
            FieldSchema(name="content", dtype=DataType.VARCHAR, max_length=65535),
            FieldSchema(name="metadata", dtype=DataType.JSON),
            FieldSchema(
                name="embedding",
                dtype=DataType.FLOAT_VECTOR,
                dim=settings.EMBEDDING_DIMENSION,
            )
        ]
        
        # 创建集合
        schema = CollectionSchema(fields, description="医疗文档向量集合")
        collection = Collection(name=self.collection_name, schema=schema)
        
        # 创建索引（提高检索性能）
        index_params = {
            "index_type": "IVF_FLAT",
            "metric_type": "COSINE",
            "params": {"nlist": 1024}
        }
        collection.create_index(field_name="embedding", index_params=index_params)

    def add_documents(self, documents: List[Dict]) -> List[str]:
        """
        添加文档到向量数据库
        
        参数：
        - documents: 文档列表，每个文档格式为 {"content": "...", "metadata": {...}}
        
        返回：
        - List[str]: 添加成功的文档ID列表
        
        处理流程：
        1. 生成唯一文档ID（UUID）
        2. 使用嵌入模型生成向量
        3. 批量插入到Milvus
        4. 刷新数据到磁盘
        """
        import uuid
        
        ids = [str(uuid.uuid4()) for _ in documents]
        return self.add_documents_with_ids(documents, ids)

    def add_documents_with_ids(
        self, documents: List[Dict], ids: list[str]
    ) -> List[str]:
        """Add documents while preserving caller-owned vector IDs."""
        if len(documents) != len(ids):
            raise ValueError("document and vector ID counts must match")
        if any(not vector_id for vector_id in ids):
            raise ValueError("vector IDs must not be empty")

        contents = []
        metadatas = []
        for doc in documents:
            contents.append(doc["content"])
            metadatas.append(doc.get("metadata", {}))

        embeddings = self.embedding.embed_documents(contents)
        if len(embeddings) != len(contents):
            raise RuntimeError(
                f"embedding count mismatch: expected {len(contents)}, got {len(embeddings)}"
            )
        
        # 批量插入
        self.collection.insert([ids, contents, metadatas, embeddings])
        self.collection.flush()
        
        return ids

    def upsert_documents_with_ids(self, documents: List[Dict], ids: list[str]) -> List[str]:
        if len(documents) != len(ids) or any(not item for item in ids):
            raise ValueError("Document IDs do not match documents")
        contents = [doc["content"] for doc in documents]
        vectors = self.embedding.embed_documents(contents)
        if len(vectors) != len(contents):
            raise RuntimeError("Embedding count does not match documents")
        self.collection.upsert([ids, contents, [doc.get("metadata", {}) for doc in documents], vectors],
                               timeout=settings.MILVUS_WRITE_TIMEOUT_SECONDS)
        self.collection.flush(timeout=settings.MILVUS_WRITE_TIMEOUT_SECONDS)
        return ids

    def similarity_search(self, query: str, top_k: int = 5, filter_expr: str | None = None) -> List[Dict]:
        """
        相似度检索
        
        参数：
        - query: 查询文本
        - top_k: 返回的最相似文档数量，默认5
        
        返回：
        - List[Dict]: 匹配的文档列表，每个文档包含 content, metadata, score
        
        检索配置：
        - 度量类型：COSINE（余弦相似度）
        - nprobe: 10（检索时访问的簇数量）
        """
        # 生成查询向量
        return self.search_embedding(self.embedding.embed_query(query), top_k, filter_expr)

    def search_embedding(
        self, query_embedding: list[float], top_k: int, filter_expr: str | None = None, *, strong: bool = False,
    ) -> List[Dict]:
        
        # 检索参数
        search_params = {
            "metric_type": "COSINE",
            "params": {"nprobe": 10}
        }
        
        # 执行检索
        search_kwargs = {
            "data": [query_embedding],
            "anns_field": "embedding",
            "param": search_params,
            "limit": top_k,
            "output_fields": ["content", "metadata"],
        }
        if filter_expr:
            search_kwargs["expr"] = filter_expr
        if strong:
            search_kwargs["consistency_level"] = "Strong"
            search_kwargs["timeout"] = settings.MILVUS_HEALTH_TIMEOUT_SECONDS
        results = self.collection.search(**search_kwargs)
        
        # 处理检索结果
        documents = []
        for hit in results[0]:
            documents.append({
                "id": hit.id,
                "content": hit.entity.get("content"),
                "metadata": hit.entity.get("metadata"),
                "score": hit.score
            })
        
        return documents

    def delete_by_ids(self, ids: list[str]) -> bool:
        if not ids:
            return True
        quoted_ids = ", ".join(f'"{item}"' for item in ids)
        self.collection.delete(expr=f"id in [{quoted_ids}]")
        self.collection.flush()
        return True

    def list_ids_by_metadata(self, metadata: dict[str, str]) -> list[str]:
        if not metadata:
            raise ValueError("metadata filter must not be empty")
        expressions = [f'metadata["{key}"] == {json.dumps(value)}' for key, value in metadata.items()]
        rows = self.collection.query(
            expr=" and ".join(expressions),
            output_fields=["id"],
            limit=16384,
        )
        return [str(row["id"]) for row in rows]

    def upsert_metadata(self, vector_id: str, metadata: dict) -> bool:
        rows = self.collection.query(
            expr=f'id == "{vector_id}"',
            output_fields=["id", "content", "metadata", "embedding"],
            limit=1,
        )
        if not rows:
            return False
        row = rows[0]
        merged_metadata = {**(row.get("metadata") or {}), **metadata}
        self.collection.upsert(
            [
                [row["id"]],
                [row["content"]],
                [merged_metadata],
                [row["embedding"]],
            ]
        )
        self.collection.flush()
        return True

    def bulk_upsert_metadata(self, metadata_by_id: dict[str, dict]) -> int:
        if not metadata_by_id:
            return 0

        vector_ids = list(metadata_by_id.keys())
        batch_size = 200
        updated = 0

        for start in range(0, len(vector_ids), batch_size):
            batch_ids = vector_ids[start : start + batch_size]
            quoted_ids = ", ".join(f'"{vector_id}"' for vector_id in batch_ids)
            rows = self.collection.query(
                expr=f"id in [{quoted_ids}]",
                output_fields=["id", "content", "metadata", "embedding"],
                limit=len(batch_ids),
            )
            if not rows:
                continue

            ids: list[str] = []
            contents: list[str] = []
            metadatas: list[dict] = []
            embeddings: list[list[float]] = []

            for row in rows:
                vector_id = row["id"]
                merged_metadata = {**(row.get("metadata") or {}), **metadata_by_id[vector_id]}
                ids.append(vector_id)
                contents.append(row["content"])
                metadatas.append(merged_metadata)
                embeddings.append(row["embedding"])

            self.collection.upsert([ids, contents, metadatas, embeddings])
            updated += len(ids)

        self.collection.flush()
        return updated

    def get_all_documents(self, limit: int = 10000) -> List[Dict]:
        """
        获取集合中的文档内容和元数据，用于构建BM25稀疏索引。

        Milvus query 需要一个恒真的表达式，这里使用主键非空过滤。
        """
        results = self.collection.query(
            expr='id != ""',
            output_fields=["id", "content", "metadata"],
            limit=limit,
        )
        return [
            {
                "id": item.get("id"),
                "content": item.get("content"),
                "metadata": item.get("metadata") or {},
                "score": 0.0,
            }
            for item in results
        ]

    def get_documents_by_ids(self, ids: list[str]) -> List[Dict]:
        if not ids:
            return []
        expression = "id in [" + ", ".join(json.dumps(value) for value in ids) + "]"
        rows = self.collection.query(expr=expression, output_fields=["id", "content", "metadata"], limit=len(ids))
        return [{"id": row.get("id"), "content": row.get("content"), "metadata": row.get("metadata") or {}} for row in rows]

    def count_documents(self) -> int:
        """Return active entities, excluding historical upsert tombstones."""
        rows = self.collection.query(
            expr='id != ""',
            output_fields=["id"],
            limit=10001,
        )
        return len(rows)

    def delete_collection(self) -> bool:
        """
        删除集合
        
        返回：
        - bool: 删除是否成功
        
        注意：此操作会删除整个集合及其所有数据，需要谨慎使用
        """
        if utility.has_collection(self.collection_name):
            Collection(self.collection_name).drop()
            return True
        return False

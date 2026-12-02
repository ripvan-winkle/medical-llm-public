"""
项目配置管理模块

集中管理所有配置项，通过环境变量或.env文件进行配置。
使用pydantic_settings进行类型安全的配置解析。

配置加载优先级：
1. 环境变量
2. .env文件
3. 默认值

配置分类：
- 项目配置：项目名称、API前缀、密钥等
- 数据库配置：MySQL连接信息
- 缓存配置：Redis连接信息
- 向量数据库配置：Milvus连接信息
- LLM配置：大语言模型相关配置
- 嵌入模型配置：文本嵌入模型相关配置

扩展规则：
- 新增配置项请在此类中添加
- 配置项命名使用大写蛇形命名法
- 敏感配置通过环境变量注入，不要硬编码
"""

from pydantic import Field, PositiveInt, field_validator, model_validator
from pydantic_settings import BaseSettings
from dotenv import load_dotenv
import os
from pathlib import Path

# 加载.env文件
load_dotenv()

# 项目根目录计算
# 当前文件位置: medical-ai-service/app/core/config.py
# 需要指向: medical-ai-mvp/
BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
DEFAULT_PROMPT_CONFIG_DIR = BASE_DIR / "medical-ai-service" / "config" / "prompts"
DEFAULT_METRICS_SQLITE_PATH = BASE_DIR / "data" / "metrics.db"
DEFAULT_PAPER_STORAGE_ROOT = BASE_DIR / "data" / "papers"

# 构建本地模型路径（优先使用本地模型，避免网络下载）
LOCAL_MODEL_PATH = BASE_DIR / "data" / "models" / "bge-large-zh-v1.5"
LOCAL_QWEN3_MODEL_PATH = BASE_DIR / "data" / "models" / "Qwen3-Embedding-0.6B"
LOCAL_QWEN3_RERANKER_MODEL_PATH = BASE_DIR / "data" / "models" / "Qwen3-Reranker-0.6B"
DEFAULT_EMBEDDING_PROVIDER = "qwen3"
DEFAULT_MILVUS_COLLECTION_NAME = "medical_docs_qwen3"


def _csv_list_env(name: str, default: str) -> list[str]:
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def _optional_float_env(name: str) -> float | None:
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else None


class Settings(BaseSettings):
    WORKSPACE_MANAGEMENT_PROTECTED_IDS: list[PositiveInt] = Field(default_factory=list)
    GUEST_LEASE_SECONDS: int = Field(default=90, ge=30)
    GUEST_CREATION_PER_HOUR: int = Field(default=5, ge=1)
    GUEST_SESSION_HOURS: int = Field(default=24, ge=1)
    GUEST_GENERATION_LIMIT: int = Field(default=10, ge=1)
    GUEST_CONCURRENCY_LIMIT: int = Field(default=1, ge=1)
    GUEST_SAMPLE_WORKSPACE_KEY: str = "aidd-sample"
    EVALUATION_SUMMARY_PATH: str | None = None
    """项目配置类"""
    
    # ========== 项目配置 ==========
    PROJECT_NAME: str = os.getenv("PROJECT_NAME", "Medical AI MVP")
    API_V1_STR: str = os.getenv("API_V1_STR", "/api/v1")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "")  # JWT密钥，生产环境必须通过环境变量提供
    ALGORITHM: str = os.getenv("ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 15))
    CORS_ORIGINS: str = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    AUTH_ALLOWED_ORIGINS: str = os.getenv("AUTH_ALLOWED_ORIGINS", "")
    AUTH_COOKIE_SECURE: bool = os.getenv("AUTH_COOKIE_SECURE", "false").lower() == "true"
    AUTH_REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.getenv("AUTH_REFRESH_TOKEN_EXPIRE_DAYS", 7))
    EVIDENCE_MODEL_WAIT_SECONDS: int = int(os.getenv("EVIDENCE_MODEL_WAIT_SECONDS", "60"))
    RATE_LIMIT_ENABLED: bool = os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"
    RATE_LIMIT_PER_MINUTE: int = int(os.getenv("RATE_LIMIT_PER_MINUTE", 60))
    METRICS_STORE_BACKEND: str = os.getenv("METRICS_STORE_BACKEND", "sqlite")
    METRICS_SQLITE_PATH: str = os.getenv("METRICS_SQLITE_PATH", str(DEFAULT_METRICS_SQLITE_PATH))
    METRICS_MEMORY_CAPACITY: int = int(os.getenv("METRICS_MEMORY_CAPACITY", 5000))
    STARTUP_READINESS_CHECK: bool = os.getenv("STARTUP_READINESS_CHECK", "true").lower() == "true"
    REMOTE_RUNTIME_ONLY: bool = False

    # ========== MySQL配置 ==========
    MYSQL_HOST: str = os.getenv("MYSQL_HOST", "localhost")
    MYSQL_PORT: int = int(os.getenv("MYSQL_PORT", 3306))
    MYSQL_USER: str = os.getenv("MYSQL_USER", "medical_user")
    MYSQL_PASSWORD: str = os.getenv("MYSQL_PASSWORD", "replace-with-your-mysql-password")
    MYSQL_DATABASE: str = os.getenv("MYSQL_DATABASE", "medical_ai")

    # ========== Redis配置 ==========
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT: int = int(os.getenv("REDIS_PORT", 6379))
    REDIS_DB: int = int(os.getenv("REDIS_DB", 0))

    # ========== Milvus向量数据库配置 ==========
    MILVUS_HOST: str = os.getenv("MILVUS_HOST", "localhost")
    MILVUS_PORT: int = int(os.getenv("MILVUS_PORT", 19530))
    MILVUS_COLLECTION_NAME: str = os.getenv("MILVUS_COLLECTION_NAME", DEFAULT_MILVUS_COLLECTION_NAME)
    MILVUS_WORKSPACE_PREFIX: str = os.getenv("MILVUS_WORKSPACE_PREFIX", "workspace_")
    MILVUS_LOAD_TIMEOUT_SECONDS: int = Field(default=30, ge=1)
    MILVUS_HEALTH_TIMEOUT_SECONDS: float = Field(default=10, gt=0, le=30)
    MILVUS_WRITE_TIMEOUT_SECONDS: int = Field(default=30, ge=1)
    REVIEW_TIMEOUT_SECONDS: int = Field(default=30, ge=1)
    REVIEW_MAX_INPUT_CHARS: int = Field(default=50000, ge=1)
    REVIEW_MAX_OUTPUT_CHARS: int = Field(default=20000, ge=1)
    REVIEW_MAX_CONCURRENT: int = Field(default=4, ge=1)

    # ========== Neo4j知识图谱配置 ==========
    NEO4J_URI: str = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    NEO4J_USERNAME: str = os.getenv("NEO4J_USERNAME", "neo4j")
    NEO4J_PASSWORD: str = os.getenv("NEO4J_PASSWORD", "replace-with-your-neo4j-password")

    # ========== 通义千问配置 ==========
    DASHSCOPE_API_KEY: str = os.getenv("DASHSCOPE_API_KEY", "")
    # 模型统一入口：只需修改此字段或 .env 中 QWEN_MODEL 即可切换模型
    QWEN_MODEL: str = "qwen3.8-flash"
    QWEN_PROTECTED_REGION: str = os.getenv("QWEN_PROTECTED_REGION", "")
    QWEN_PROTECTED_BASE_URL: str = os.getenv("QWEN_PROTECTED_BASE_URL", "")
    QWEN_PROTECTED_TIMEOUT_SECONDS: float = Field(default=45.0, gt=0, le=45)

    # ========== LLM配置 ==========
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "qwen")  # 支持: qwen, deepseek, openai
    LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", 0.1))
    LLM_MAX_TOKENS: int = int(os.getenv("LLM_MAX_TOKENS", 2048))
    CITATION_TRANSLATION_MAX_CHARS: int = int(os.getenv("CITATION_TRANSLATION_MAX_CHARS", 480))
    CITATION_TRANSLATION_MAX_TOKENS: int = int(os.getenv("CITATION_TRANSLATION_MAX_TOKENS", 512))
    CITATION_TRANSLATION_TIMEOUT_SECONDS: float = float(os.getenv("CITATION_TRANSLATION_TIMEOUT_SECONDS", 12))
    DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")
    DEEPSEEK_TIMEOUT_SECONDS: float = Field(default=45.0, gt=0)
    DEEPSEEK_MAX_RETRIES: int = Field(default=1, ge=0, le=5)
    PROTECTED_GROUNDED_ANSWER_ENABLED: bool = True
    PROTECTED_RAG_ENABLED: bool = os.getenv("PROTECTED_RAG_ENABLED", "false").lower() == "true"
    MEMBER_CHAT_ENABLED: bool = True
    ACADEMIC_TEAM_AUTO_CHAT_ENABLED: bool = False
    ACADEMIC_TEACHING_SCOPE_ENABLED: bool = False
    ACADEMIC_TEAM_MAX_COLLECTIONS: int = Field(default=32, ge=1, le=128)
    PROTECTED_RAG_CAPACITY: int = Field(default=2, ge=1, le=64)
    PROTECTED_RAG_CLAIM_DELAY_SECONDS: float = Field(default=5.0, gt=0, lt=45)
    PROTECTED_RAG_MAX_BATCHES: int = Field(default=512, ge=1, le=4096)
    PROTECTED_RAG_STOP_HANDOFF_WAIT_SECONDS: float = Field(default=3.0, gt=0, le=15)

    # ========== 嵌入模型配置 ==========
    EMBEDDING_PROVIDER: str = os.getenv("EMBEDDING_PROVIDER", DEFAULT_EMBEDDING_PROVIDER)
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", str(LOCAL_MODEL_PATH))  # 优先使用本地模型
    EMBEDDING_QWEN3_MODEL: str = os.getenv("EMBEDDING_QWEN3_MODEL", str(LOCAL_QWEN3_MODEL_PATH))
    EMBEDDING_DIMENSION: int = int(os.getenv("EMBEDDING_DIMENSION", 1024))
    EMBEDDING_BATCH_SIZE: int = int(os.getenv("EMBEDDING_BATCH_SIZE", 1))
    EMBEDDING_DEVICE: str = os.getenv("EMBEDDING_DEVICE", "cpu")
    EMBEDDING_QUERY_INSTRUCTION: str = os.getenv(
        "EMBEDDING_QUERY_INSTRUCTION",
        "Given a Chinese or English biomedical research question, retrieve relevant passages from biomedical papers that answer the question.",
    )
    EMBEDDING_ENDPOINT: str = os.getenv("EMBEDDING_ENDPOINT", "")
    EMBEDDING_TIMEOUT: float = float(os.getenv("EMBEDDING_TIMEOUT", 30))
    RERANKER_PROVIDER: str = os.getenv("RERANKER_PROVIDER", "qwen3")
    RERANKER_MODEL: str = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-large")
    RERANKER_QWEN3_MODEL: str = os.getenv("RERANKER_QWEN3_MODEL", str(LOCAL_QWEN3_RERANKER_MODEL_PATH))
    RERANKER_DEVICE: str = os.getenv("RERANKER_DEVICE", "cpu")
    RERANKER_JUDGE_PROMPT: str = os.getenv(
        "RERANKER_JUDGE_PROMPT",
        "Judge whether the Document meets the requirements based on the Query and the "
        'Instruct provided. Note that the answer can only be "yes" or "no".',
    )
    RERANKER_INSTRUCTION: str = os.getenv(
        "RERANKER_INSTRUCTION",
        "Given a biomedical research query, retrieve passages that directly provide relevant evidence.",
    )
    RERANKER_MAX_LENGTH: int = int(os.getenv("RERANKER_MAX_LENGTH", 512))
    RAG_RERANKER_ENABLED: bool = os.getenv("RAG_RERANKER_ENABLED", "true").lower() == "true"
    RAG_TOP_K: int = int(os.getenv("RAG_TOP_K", 3))
    RAG_MULTI_DOC_MAX_PER_PAPER: int = int(os.getenv("RAG_MULTI_DOC_MAX_PER_PAPER", 2))
    RAG_RETRIEVAL_K: int = int(os.getenv("RAG_RETRIEVAL_K", 8))
    RAG_RETRIEVAL_CANDIDATE_LIMIT: int = int(os.getenv("RAG_RETRIEVAL_CANDIDATE_LIMIT", 100))
    RAG_RERANK_INPUT_LIMIT: int = int(os.getenv("RAG_RERANK_INPUT_LIMIT", 30))
    RAG_MIN_SCORE: float = float(os.getenv("RAG_MIN_SCORE", 0.35))
    RAG_DISPLAY_MIN_SCORE: float = float(os.getenv("RAG_DISPLAY_MIN_SCORE", 0.55))
    RAG_DISPLAY_MIN_SCORE_MULTI_DOC: float | None = _optional_float_env("RAG_DISPLAY_MIN_SCORE_MULTI_DOC")
    RAG_HYBRID_ENABLED: bool = os.getenv("RAG_HYBRID_ENABLED", "true").lower() == "true"
    RAG_RETRIEVAL_MODE: str = os.getenv("RAG_RETRIEVAL_MODE", "hybrid")
    RRF_K: int = int(os.getenv("RRF_K", 60))
    RAG_SPARSE_WEIGHT: float = float(os.getenv("RAG_SPARSE_WEIGHT", 0.3))
    RAG_DENSE_WEIGHT: float = float(os.getenv("RAG_DENSE_WEIGHT", 0.7))
    RAG_QUERY_REWRITE_ENABLED: bool = os.getenv("RAG_QUERY_REWRITE_ENABLED", "true").lower() == "true"
    RAG_QUERY_REWRITE_MODE: str = os.getenv("RAG_QUERY_REWRITE_MODE", "light")
    RAG_KG_ENABLED: bool = os.getenv("RAG_KG_ENABLED", "true").lower() == "true"
    RAG_KG_MAX_CONTEXT_ITEMS: int = int(os.getenv("RAG_KG_MAX_CONTEXT_ITEMS", 10))
    RAG_KG_ALLOWED_QUERY_TYPES: list[str] = _csv_list_env(
        "RAG_KG_ALLOWED_QUERY_TYPES",
        "relation_reasoning,high_risk_safety",
    )
    EVALUATION_USER_ID: int | None = int(os.getenv("EVALUATION_USER_ID", "0")) or None
    PROMPT_CONFIG_DIR: str = os.getenv("PROMPT_CONFIG_DIR", str(DEFAULT_PROMPT_CONFIG_DIR))
    PAPER_STORAGE_ROOT: str = os.getenv("PAPER_STORAGE_ROOT", str(DEFAULT_PAPER_STORAGE_ROOT))
    PAPER_MAX_FILES_PER_USER: int = int(os.getenv("PAPER_MAX_FILES_PER_USER", 50))
    PAPER_MAX_STORAGE_BYTES: int = int(os.getenv("PAPER_MAX_STORAGE_BYTES", str(2 * 1024 * 1024 * 1024)))
    PAPER_MAX_UPLOAD_BYTES: int = int(os.getenv("PAPER_MAX_UPLOAD_BYTES", str(100 * 1024 * 1024)))
    PAPER_GROBID_BASE_URL: str = os.getenv("PAPER_GROBID_BASE_URL", "").rstrip("/")
    PAPER_PARSE_TIMEOUT_SECONDS: int = int(os.getenv("PAPER_PARSE_TIMEOUT_SECONDS", 180))
    PAPER_PARSE_WORKERS: int = int(os.getenv("PAPER_PARSE_WORKERS", 2))
    PAPER_PRE_READ_TIMEOUT_SECONDS: int = int(os.getenv("PAPER_PRE_READ_TIMEOUT_SECONDS", 120))
    PAPER_PRE_READ_WORKERS: int = int(os.getenv("PAPER_PRE_READ_WORKERS", 2))
    PAPER_PRE_READ_SECTION_CHARS: int = int(os.getenv("PAPER_PRE_READ_SECTION_CHARS", 12000))
    PAPER_PRE_READ_PROMPT_VERSION: str = os.getenv("PAPER_PRE_READ_PROMPT_VERSION", "v2")
    PAPER_METHOD_PROMPT_VERSION: str = os.getenv("PAPER_METHOD_PROMPT_VERSION", "v1")

    @field_validator("QWEN_MODEL")
    @classmethod
    def replace_legacy_qwen_model(cls, model: str) -> str:
        if model.strip() in {"qwen3-max", "qwen3.8-max"}:
            return "qwen3.8-flash"
        return model.strip()

    @model_validator(mode="after")
    def validate_rag_score_thresholds(self) -> "Settings":
        if self.RERANKER_PROVIDER.lower() not in {"qwen3", "bge", "keyword"}:
            raise ValueError("RERANKER_PROVIDER must be qwen3, bge, or keyword")
        if self.RERANKER_MAX_LENGTH <= 0:
            raise ValueError("RERANKER_MAX_LENGTH must be positive")
        if self.RAG_RERANK_INPUT_LIMIT <= 0:
            raise ValueError("RAG_RERANK_INPUT_LIMIT must be positive")
        if not 0 <= self.RAG_DISPLAY_MIN_SCORE <= 1:
            raise ValueError("RAG_DISPLAY_MIN_SCORE must be in [0, 1]")
        if self.RAG_DISPLAY_MIN_SCORE_MULTI_DOC is not None and not 0 <= self.RAG_DISPLAY_MIN_SCORE_MULTI_DOC <= 1:
            raise ValueError("RAG_DISPLAY_MIN_SCORE_MULTI_DOC must be in [0, 1]")
        if self.RAG_QUERY_REWRITE_MODE.lower() not in {"light", "full", "cross_lingual"}:
            raise ValueError("RAG_QUERY_REWRITE_MODE must be light, full, or cross_lingual")
        return self

    def display_min_score_for(self, *, multi_doc_mode: bool) -> float:
        if multi_doc_mode and self.RAG_DISPLAY_MIN_SCORE_MULTI_DOC is not None:
            return self.RAG_DISPLAY_MIN_SCORE_MULTI_DOC
        return self.RAG_DISPLAY_MIN_SCORE

    @property
    def LLM_CONFIG(self) -> dict:
        """LLM配置字典，传给工厂类。"""
        if self.LLM_PROVIDER.lower() == "deepseek":
            return {
                "api_key": self.DEEPSEEK_API_KEY,
                "base_url": self.DEEPSEEK_BASE_URL,
                "model": self.DEEPSEEK_MODEL,
                "temperature": self.LLM_TEMPERATURE,
                "max_tokens": self.LLM_MAX_TOKENS,
                "timeout": self.DEEPSEEK_TIMEOUT_SECONDS,
                "max_retries": self.DEEPSEEK_MAX_RETRIES,
            }
        return {
            "api_key": self.DASHSCOPE_API_KEY,
            "model": self.QWEN_MODEL,
            "temperature": self.LLM_TEMPERATURE,
            "max_tokens": self.LLM_MAX_TOKENS,
        }

    @property
    def cors_origin_list(self) -> list[str]:
        if self.CORS_ORIGINS.strip() == "*":
            return ["*"]
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def auth_allowed_origin_list(self) -> list[str]:
        origins = self.AUTH_ALLOWED_ORIGINS or self.CORS_ORIGINS
        return [origin.strip() for origin in origins.split(",") if origin.strip() and origin.strip() != "*"]

    def validate_runtime_security(self) -> None:
        if self.REMOTE_RUNTIME_ONLY and (
            self.EMBEDDING_PROVIDER.lower() != "remote"
            or (self.RAG_RERANKER_ENABLED and self.RERANKER_PROVIDER.lower() != "keyword")
        ):
            raise ValueError("Remote runtime requires remote embedding and disabled or keyword reranking")
        provider = self.LLM_PROVIDER.lower()
        if provider == "deepseek" and not self.DEEPSEEK_API_KEY:
            raise ValueError(
                "DEEPSEEK_API_KEY is required. "
                "Set it via environment variable: export DEEPSEEK_API_KEY=your-key"
            )
        if provider == "qwen" and not self.DASHSCOPE_API_KEY:
            raise ValueError(
                "DASHSCOPE_API_KEY is required. "
                "Set it via environment variable: export DASHSCOPE_API_KEY=your-key"
            )
        weak_secret_values = {"", "replace-with-a-long-random-secret", "your-generated-secret-key-here"}
        if self.SECRET_KEY in weak_secret_values or len(self.SECRET_KEY) < 32:
            raise ValueError(
                "SECRET_KEY must be set to a strong random value. "
                "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
            )
        if not self.AUTH_COOKIE_SECURE and any(
            origin.startswith("https://") for origin in self.auth_allowed_origin_list
        ):
            raise ValueError("AUTH_COOKIE_SECURE must be true when HTTPS auth origins are configured")

    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        """
        生成SQLAlchemy数据库连接URI
        
        返回：
        - str: MySQL连接字符串
        """
        return f"mysql+pymysql://{self.MYSQL_USER}:{self.MYSQL_PASSWORD}@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DATABASE}"

    @property
    def SERVICE_ROOT(self) -> Path:
        return BASE_DIR / "medical-ai-service"


# 创建全局配置实例
settings = Settings()

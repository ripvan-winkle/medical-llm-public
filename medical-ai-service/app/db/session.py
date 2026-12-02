"""
数据库会话管理模块

配置SQLAlchemy数据库连接和会话工厂。

配置来源：
- SQLALCHEMY_DATABASE_URI: MySQL连接字符串

使用方式：
from app.db.session import SessionLocal, Base

# 创建数据库会话
db = SessionLocal()

# 定义模型
class MyModel(Base):
    __tablename__ = "my_table"
    # ...
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from ..core.config import settings

# 创建数据库引擎
# pool_pre_ping 避免长时间运行后复用已被 MySQL 关闭的空闲连接。
engine = create_engine(
    settings.SQLALCHEMY_DATABASE_URI,
    pool_pre_ping=True,
    pool_recycle=1800,
)

# 创建会话工厂
# autocommit=False: 手动控制事务提交
# autoflush=False: 禁用自动刷新
# expire_on_commit=False: commit 后不过期已加载实例的属性。
#   关键原因：StreamingResponse(SSE) 的生成器在响应返回、get_db 会话已 close 之后才执行，
#   若 commit 触发属性过期，生成器内再访问 current_user.id / conversation.id 会向已关闭会话
#   刷新 → DetachedInstanceError，导致流式崩溃、前端被迫降级非流式、浏览器报
#   ERR_INCOMPLETE_CHUNKED_ENCODING。本项目所有时间戳均为 Python 端默认（default=utc_now_naive），
#   无服务端默认需回填，故关闭过期是安全的。
SessionLocal = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)

# 创建模型基类
# 所有SQLAlchemy模型都应继承此类
class Base(DeclarativeBase):
    pass

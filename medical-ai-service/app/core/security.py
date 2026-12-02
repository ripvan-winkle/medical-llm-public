"""
安全模块

提供JWT令牌生成和密码加密功能。

功能说明：
1. JWT令牌管理：创建访问令牌
2. 密码安全：验证密码、生成密码哈希

依赖：
- PyJWT: JWT令牌处理
- bcrypt: 密码哈希

扩展规则：
- 密码哈希格式保持 bcrypt，与存量哈希兼容
- JWT过期时间可通过配置文件调整
"""

from datetime import timedelta
from typing import Any, Union
import bcrypt
import jwt
from app.common.time import utc_now_naive
from .config import settings


def create_access_token(subject: Union[str, Any], expires_delta: timedelta | None = None) -> str:
    """
    创建JWT访问令牌
    
    参数：
    - subject: 令牌主题，通常为用户ID
    - expires_delta: 过期时间增量，如果为None则使用默认配置
    
    返回：
    - str: JWT令牌字符串
    
    令牌内容：
    - exp: 过期时间
    - sub: 用户标识
    """
    if expires_delta:
        expire = utc_now_naive() + expires_delta
    else:
        expire = utc_now_naive() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    # 构建令牌负载
    to_encode = {"exp": expire, "sub": str(subject)}
    
    # 使用HS256算法签名
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    验证密码是否正确
    
    参数：
    - plain_password: 用户输入的明文密码
    - hashed_password: 数据库中存储的哈希密码
    
    返回：
    - bool: 验证是否通过
    """
    try:
        return bcrypt.checkpw(plain_password.encode(), hashed_password.encode())
    except ValueError:
        return False


def get_password_hash(password: str) -> str:
    """
    生成密码哈希
    
    参数：
    - password: 用户输入的明文密码
    
    返回：
    - str: 加密后的哈希密码
    """
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

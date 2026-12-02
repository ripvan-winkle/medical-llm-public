"""
API依赖模块

提供FastAPI依赖注入所需的函数。

功能说明：
1. get_db: 获取数据库会话
2. get_current_user: 获取当前登录用户

使用方式：
from app.api.deps import get_db, get_current_user

@router.get("/")
def get_items(db: Session = Depends(get_db), user = Depends(get_current_user)):
    pass
"""

from collections.abc import Callable
from typing import Generator
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import jwt
from jwt import InvalidTokenError as JWTError
from sqlalchemy.orm import Session
from ..db.session import SessionLocal
from ..core.config import settings
from app.db.models import User
from app.services.auth_service import get_user_by_id
from app.services.permission_service import validate_role

# 创建HTTPBearer安全依赖
security = HTTPBearer(auto_error=False)


def get_db() -> Generator:
    """
    获取数据库会话
    
    返回：
    - Generator[Session]: SQLAlchemy数据库会话
    
    使用方式：
    db: Session = Depends(get_db)
    
    注意：
    - 会话在请求结束后自动关闭
    - 使用yield模式确保资源正确释放
    """
    try:
        db = SessionLocal()
        yield db
    finally:
        db.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    """
    获取当前登录用户
    
    参数：
    - credentials: HTTPBearer凭证
    - db: 数据库会话
    
    返回：
    - User: 当前登录用户
    
    异常：
    - HTTPException(401): 凭证验证失败时
    
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    try:
        if credentials is None:
            raise credentials_exception
        # 解码JWT令牌
        payload = jwt.decode(
            credentials.credentials, settings.SECRET_KEY, algorithms=[settings.ALGORITHM]
        )
        user_id = payload.get("sub")
        if user_id is None:
            raise credentials_exception
        user_id = int(user_id)
    except JWTError:
        raise credentials_exception
    except ValueError:
        raise credentials_exception

    user = get_user_by_id(db, user_id)
    if user is None or not user.is_active:
        raise credentials_exception
    from app.services.guest_access_service import check_guest_expiry
    check_guest_expiry(user)
    return user


def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    return current_user


def require_role(*roles: str) -> Callable[[User], User]:
    allowed_roles = {validate_role(role) for role in roles}

    def dependency(current_user: User = Depends(get_current_active_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return current_user

    return dependency

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_role
from app.core.security import get_password_hash
from app.db.models import User
from app.schemas.user import (
    CreateUserRequest,
    UpdateRoleRequest,
    UpdateTeamRequest,
    UpdateUserRequest,
    UserRead,
)
from app.services.permission_service import ROLE_ADMIN, ROLE_SUPER_ADMIN, VALID_ROLES, VALID_TEAM_VALUES
from app.services.request_boundary_foundation import lock_boundary_row
from app.services.workspace_management import ordinary_team_member

router = APIRouter()


@router.post("/users", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_user(
    request: CreateUserRequest,
    _: User = Depends(require_role(ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    if db.query(User).filter(User.username == request.username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")
    user = User(
        username=request.username,
        hashed_password=get_password_hash(request.password),
        role=request.role,
        team_value=request.team_value,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.get("/users", response_model=list[UserRead])
def list_users(
    team_value: str | None = Query(default=None),
    role: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(require_role(ROLE_ADMIN, ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    if team_value is not None and team_value not in VALID_TEAM_VALUES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid team_value")
    if role is not None and role not in VALID_ROLES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid role")

    actor = lock_boundary_row(db, User, current_user.id)
    if actor is None or not actor.is_active or actor.is_guest or actor.role not in (ROLE_ADMIN, ROLE_SUPER_ADMIN):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    query = db.query(User)
    if actor.role == ROLE_ADMIN:
        query = query.filter(ordinary_team_member())
    if team_value:
        query = query.filter(User.team_value == team_value)
    if role:
        query = query.filter(User.role == role)
    return (
        query.order_by(User.created_at.desc(), User.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )


@router.get("/users/{user_id}", response_model=UserRead)
def get_user(
    user_id: int,
    _: User = Depends(require_role(ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.patch("/users/{user_id}", response_model=UserRead)
def update_user(
    user_id: int,
    request: UpdateUserRequest,
    current_user: User = Depends(require_role(ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    """
    更新用户角色和/或团队（支持幂等性）

    权限规则：
    - 只有超管可以调用此接口
    - 如果项目中超管数量 >= 2，任何超管都可以降低自己或其他超管的权限
    - 如果项目中只有 1 位超管，该超管不能降低自己的权限（防止失去所有超管）
    - 至少提供一个字段（role 或 team_value）
    """
    # 校验：至少提供一个字段
    if request.role is None and request.team_value is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="必须提供 role 或 team_value 至少一个字段",
        )

    user = db.query(User).filter(User.id == user_id).with_for_update().populate_existing().one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # 权限检查：当尝试降低超管权限时，需要确保不会导致项目失去所有超管
    # 场景：当前操作的是超管用户，且新角色不是超管
    if user.role == ROLE_SUPER_ADMIN and request.role is not None and request.role != ROLE_SUPER_ADMIN:
        # 统计当前项目中的超管数量
        super_admin_count = db.query(User).filter(User.role == ROLE_SUPER_ADMIN).count()

        # 如果正在修改自己的权限，且是唯一超管，则禁止
        if user.id == current_user.id and super_admin_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="无法降低权限：当前您是唯一的超级管理员，降级后将没有超级管理员可用",
            )

        # 如果正在修改其他超管的权限，且总共只有 2 个超管，则禁止（避免只剩 1 个超管后无法管理）
        # 注意：这里允许从 >= 2 降到 1，因为至少有 1 个超管保留
        # 实际业务中可以根据需求调整这个逻辑

    # 记录旧值用于日志和幂等性判断
    old_role = user.role
    old_team = user.team_value
    updated_fields = []

    # 更新角色（如果提供且与当前不同）
    if request.role is not None and request.role != old_role:
        user.role = request.role
        updated_fields.append("role")

    # 更新团队（如果提供且与当前不同）
    if request.team_value is not None and request.team_value != old_team:
        user.team_value = request.team_value
        updated_fields.append("team_value")

    # 如果没有任何实际变更，返回幂等响应
    if not updated_fields:
        return user

    # 提交数据库
    user.authorization_revision += 1
    db.commit()
    db.refresh(user)
    return user


@router.patch("/users/{user_id}/role", response_model=UserRead)
def update_user_role(
    user_id: int,
    request: UpdateRoleRequest,
    current_user: User = Depends(require_role(ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    return update_user(
        user_id,
        UpdateUserRequest(role=request.role),
        current_user,
        db,
    )


@router.patch("/users/{user_id}/team", response_model=UserRead)
def update_user_team(
    user_id: int,
    request: UpdateTeamRequest,
    current_user: User = Depends(require_role(ROLE_ADMIN, ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    actor_id = current_user.id
    locked = {identifier: lock_boundary_row(db, User, identifier) for identifier in sorted({actor_id, user_id})}
    actor, target = locked[actor_id], locked[user_id]
    if actor is None or not actor.is_active or actor.is_guest or actor.role not in (ROLE_ADMIN, ROLE_SUPER_ADMIN):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    if target is None or (actor.role == ROLE_ADMIN and db.query(User.id).filter(
        User.id == user_id, ordinary_team_member(),
    ).with_for_update().first() is None):
        raise HTTPException(status_code=404, detail="User not found")
    if target.team_value != request.team_value:
        target.team_value = request.team_value
        target.authorization_revision += 1
    db.commit()
    db.refresh(target)
    return target

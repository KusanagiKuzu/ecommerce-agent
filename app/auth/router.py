"""认证 API 路由 —— 登录、用户信息、修改密码与管理员用户管理。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_admin, get_current_user
from app.auth.schemas import (
    ChangePasswordRequest,
    CreateUserRequest,
    LoginRequest,
    TokenResponse,
    UpdateUserRequest,
    UserInfo,
)
from app.auth.security import create_access_token, hash_password, verify_password
from app.db.models import User, utc_now
from app.deps import get_db

router = APIRouter(prefix="/api/auth", tags=["认证"])


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.query(User).filter(User.username == body.username).first()
    if user is None or not verify_password(body.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="账号已被禁用"
        )

    token = create_access_token(data={"sub": user.username, "role": user.role})
    user.last_login = utc_now()
    db.commit()

    return TokenResponse(
        access_token=token,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
    )


@router.get("/me", response_model=UserInfo)
def me(current_user: UserInfo = Depends(get_current_user)) -> UserInfo:
    return current_user


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest,
    current_user: UserInfo = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    user = db.query(User).filter(User.username == current_user.username).first()
    if user is None or not verify_password(body.old_password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="旧密码错误"
        )

    user.hashed_password = hash_password(body.new_password)
    db.commit()
    return {"message": "密码修改成功"}


# ── 管理员接口 ──


@router.get("/admin/users")
def list_users(
    current_admin: UserInfo = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    users = db.query(User).order_by(User.created_at.desc()).all()
    return [
        {
            "username": u.username,
            "display_name": u.display_name or u.username,
            "role": u.role,
            "is_active": u.is_active,
            "last_login": u.last_login.isoformat() if u.last_login else None,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


@router.post("/admin/users", status_code=status.HTTP_201_CREATED)
def create_user(
    body: CreateUserRequest,
    current_admin: UserInfo = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict:
    existing = db.query(User).filter(User.username == body.username).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="用户名已存在"
        )

    user = User(
        username=body.username,
        hashed_password=hash_password(body.password),
        display_name=body.display_name or body.username,
        role=body.role,
        is_active=True,
        created_at=utc_now(),
    )
    db.add(user)
    db.commit()
    return {
        "message": "用户创建成功",
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
    }


@router.patch("/admin/users/{username}")
def update_user(
    username: str,
    body: UpdateUserRequest,
    current_admin: UserInfo = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict:
    user = db.query(User).filter(User.username == username).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在"
        )
    if user.username == current_admin.username and body.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="不能禁用当前登录的管理员账号"
        )
    if user.username == current_admin.username and body.role and body.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="不能降级当前登录的管理员角色"
        )

    if body.display_name is not None:
        user.display_name = body.display_name or user.username
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password is not None:
        user.hashed_password = hash_password(body.password)

    db.commit()
    return {
        "message": "用户已更新",
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "is_active": user.is_active,
    }

"""JWT 令牌 + 密码哈希 —— 企业内网认证。直接使用 bcrypt + python-jose。"""
from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import bcrypt
from jose import JWTError, jwt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import User, utc_now

ALGORITHM: str = "HS256"


def _secret_key() -> str:
    return os.getenv("JWT_SECRET", "electric-agent-dev-secret-change-in-production")


def _expire_hours() -> int:
    return int(os.getenv("JWT_EXPIRE_HOURS", "24"))


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(UTC) + (expires_delta or timedelta(hours=_expire_hours()))
    to_encode.update({"exp": expire, "iat": datetime.now(UTC)})
    return jwt.encode(to_encode, _secret_key(), algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, _secret_key(), algorithms=[ALGORITHM])
    except JWTError:
        return None


def ensure_default_admin(
    db: Session,
    *,
    username: str = "admin",
    password: str = "admin123",
) -> None:
    """当系统中尚无任何用户时，初始化默认管理员账号以确保首次可直接登录。"""
    total = db.scalar(select(func.count(User.id))) or 0
    if total > 0:
        return
    admin = User(
        username=username,
        hashed_password=hash_password(password),
        display_name="系统管理员",
        role="admin",
        is_active=True,
        created_at=utc_now(),
    )
    db.add(admin)
    db.commit()

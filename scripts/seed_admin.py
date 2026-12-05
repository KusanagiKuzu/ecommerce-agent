"""初始化管理员账号 —— 首次部署或重置管理员时运行。

用法:
    python scripts/seed_admin.py
    python scripts/seed_admin.py --username admin --password mypass
"""
from __future__ import annotations

import argparse
import sys
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth.security import hash_password
from app.db.models import Base, User, utc_now
from app.db.session import build_session_factory, ensure_sqlite_dev_schema
from app.env import Settings

settings = Settings.from_env()
factory = build_session_factory(settings.database_url)
engine = factory.kw["bind"]
Base.metadata.create_all(engine)
ensure_sqlite_dev_schema(engine)

parser = argparse.ArgumentParser(description="创建或更新管理员账号")
parser.add_argument("--username", default="admin")
parser.add_argument("--password", default=None)
parser.add_argument("--role", default="admin", choices=["admin", "user"])
parser.add_argument("--display-name", default=None)
parser.add_argument("--reset-password", action="store_true", help="若用户已存在则更新其密码")
args = parser.parse_args()

password = args.password or getpass(f"请输入 {args.username} 的密码: ")

db = factory()
try:
    existing = db.query(User).filter(User.username == args.username).first()
    if existing:
        if args.reset_password:
            existing.hashed_password = hash_password(password)
            existing.role = args.role
            existing.is_active = True
            if args.display_name:
                existing.display_name = args.display_name
            db.commit()
            print(f"已重置用户密码: {args.username}")
        else:
            print(f"用户 '{args.username}' 已存在 — 跳过（如需重置请加 --reset-password）")
        sys.exit(0)

    user = User(
        username=args.username,
        hashed_password=hash_password(password),
        display_name=args.display_name or args.username,
        role=args.role,
        is_active=True,
        created_at=utc_now(),
    )
    db.add(user)
    db.commit()
    print(f"管理员账号创建成功: {args.username}")
finally:
    db.close()

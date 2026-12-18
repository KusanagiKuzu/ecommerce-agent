"""在已初始化的离线 SQLite 副本上核对 store_daily，管理调查成员。

python scripts/investigation_membership.py --db copy.db
python scripts/investigation_membership.py --db copy.db --store A --grant alice --confirm
python scripts/investigation_membership.py --db copy.db --store A --revoke alice --confirm

确认前另行核实同一平台内店名对应唯一外部店铺。历史表没有外部店铺 ID。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from itertools import groupby
from pathlib import Path

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import Investigation, StoreDaily, StoreMembership, User
from app.importers.tabular import VALID_PLATFORMS


def quarantine_reason(store: str, platforms: set[str]) -> str | None:
    if not store or store.strip() != store:
        return "店名为空或含首尾空白"
    if not platforms <= VALID_PLATFORMS:
        return "平台缺失或未知"
    if len(platforms) > 1:
        return "同名店铺存在多个平台"
    return None


def check_sources(db: Session, store: str | None, *, allow_legacy=False):
    platforms = defaultdict(set)
    previous = defaultdict(set)
    schema = inspect(db.connection())
    for model in (StoreDaily, StoreMembership, Investigation):
        if allow_legacy and model != StoreDaily and not schema.has_table(model.__tablename__):
            continue  # 旧副本在建表之前也能只读核对。
        sources = select(model.store, model.platform).distinct()
        if store is not None:
            sources = sources.where(model.store == store)
        for name, value in db.execute(sources):
            if model == StoreDaily:
                platforms[name].add((value or "").strip().lower())
            else:
                previous[name].add(value)
    reasons = {}
    for name, values in platforms.items():
        reasons[name] = quarantine_reason(name, values)
        if not reasons[name] and previous[name] - values:
            reasons[name] = "历史授权或调查平台与当前来源不一致，请先隔离并核对历史归属"
    return platforms, reasons


def audit(db: Session, store: str | None):
    _, reasons = check_sources(db, store, allow_legacy=True)
    daily = StoreDaily
    rows = select(daily.store, daily.day, daily.platform, daily.sales, daily.ad_spend, daily.orders)
    if store is not None:
        rows = rows.where(daily.store == store)
    # 逐行读取定点金额，按原始来源分组，避免 SQLite SUM 浮点误差和跨平台合计。
    ordered = db.execute(rows.order_by(daily.store, daily.day, daily.platform))
    for (name, day, platform), group in groupby(ordered, key=lambda row: row[:3]):
        report = dict(store=name, day=day.isoformat(), platform=platform, rows=0,
                      quarantine_reason=reasons[name])
        fields = ("sales", "ad_spend", "orders")
        missing = dict.fromkeys(fields, 0)
        for row in group:
            report["rows"] += 1
            for field in fields:
                value = row._mapping[field]
                if value is None:
                    missing[field] += 1
                else:
                    report[field] = report.get(field, 0) + value
        for field in fields:
            report.setdefault(field, None)
        yield {**report, "missing": missing}


def change(db: Session, store: str, username: str, grant: bool) -> dict:
    user = db.scalar(select(User).where(User.username == username))
    if user is None or (grant and not user.is_active):
        raise ValueError("用户不存在或不能授权给停用用户")
    member = db.get(StoreMembership, {"store": store, "user_id": user.id})
    if grant:
        platforms, reasons = check_sources(db, store)
        if reason := reasons.get(store, "无经营明细"):
            raise ValueError(reason)
        platform = next(iter(platforms[store]))
        if member is None:
            db.add(StoreMembership(store=store, user_id=user.id, platform=platform))
    elif member is not None:
        db.delete(member)
    return dict(store=store, username=username, granted=grant, changed=grant != (member is not None))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, required=True, help="已有 SQLite 副本")
    parser.add_argument("--store")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--grant", metavar="USERNAME")
    actions.add_argument("--revoke", metavar="USERNAME")
    parser.add_argument("--confirm", action="store_true", help="确认已核对店铺归属并写入成员关系")
    args = parser.parse_args(argv)
    write = args.grant is not None or args.revoke is not None
    if write != args.confirm or (write and args.store is None):
        parser.error("写入须同时指定 --store、--grant 或 --revoke 以及 --confirm")
    if not args.db.is_file():
        parser.error("请指定已有 SQLite 文件")
    uri = args.db.resolve().as_uri() + ("?mode=rw" if write else "?mode=ro")
    engine = create_engine("sqlite://", creator=lambda: sqlite3.connect(uri, uri=True))
    try:
        with Session(engine) as db:
            db.connection().exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
            if write:
                result = change(db, args.store, args.grant or args.revoke, args.grant is not None)
                db.commit()
                print(json.dumps(result, ensure_ascii=False))
            else:
                for report in audit(db, args.store):
                    print(json.dumps(report, ensure_ascii=False, default=str))
    except ValueError as exc:
        parser.error(str(exc))
    except SQLAlchemyError:
        parser.error("无法操作 SQLite 副本，请检查文件、表结构及占用情况")
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()

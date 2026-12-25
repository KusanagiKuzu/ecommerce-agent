"""京东隔离站的历史候选和人工关联。这里没有外部采集入口。"""
import re
from datetime import datetime

from sqlalchemy import Column, Date, Integer, String, Table, delete, select

from app.db.models import Watch
from app.db.session import dialect_insert
from app.integrations.kleardata import records
from app.services.competitors import product_identity, WATCH_PRODUCT_URLS, SHANGHAI
from app.services.simulated_store import STORE, metadata, clock

candidates = Table("jd_market_candidates", metadata,
    Column("product_id", String(100), primary_key=True), Column("title", String(180), nullable=False),
    Column("through", String(7), nullable=False), Column("collected", Date, nullable=False))
links = Table("jd_watch_links", metadata,
    Column("owner", String(64), primary_key=True), Column("store", String(100), primary_key=True),
    Column("sku", String(128), primary_key=True), Column("product_id", String(100), primary_key=True),
    Column("watch_id", Integer, nullable=False), Column("case_id", Integer, nullable=False),
    Column("confirmed", Date, nullable=False))

attempts = Table("jd_detail_attempts", metadata,
    Column("product_id", String(100), primary_key=True), Column("checked", Date, nullable=False),
    Column("reason", String(64), nullable=False))


def record_attempt(db, pid, checked, reason):
    if reason not in ("approval_stale", "collection_failed"):
        raise ValueError("不支持的京东详情状态")
    if not db.scalar(select(candidates.c.product_id).filter_by(product_id=pid)):
        raise ValueError("详情回执未匹配候选")
    db.execute(dialect_insert(db, attempts).values(
        product_id=pid, checked=checked, reason=reason).on_conflict_do_nothing())


READ = re.compile(r"(?:查看京东候选|查看已关联竞品|查看竞品复盘|竞品价格有变化吗)(?: #[0-9]{1,9})?[。?？]?")
WRITE = re.compile(r"(确认关注并关联|解除关联)京东商品 ([0-9]{1,32}) #([0-9]{1,9})[。]?")


def import_receipt(db, payload, collected):
    """仅接受已核验的这批只含标题的历史搜索回执，防止误用预览或更新覆盖。"""
    meta = payload.get("meta") or {}
    billing = meta.get("billing") or {}
    rows = records(payload)
    if (billing.get("billing_mode") != "live" or billing.get("charged_credits") != 3
            or meta.get("status") != "ambiguous" or meta.get("truncated") is not True
            or meta.get("candidate_count") != 3 or meta.get("data_through") != {"JD": "2026-11"}
            or len(rows) != 3 or len({r.get("product_id") for r in rows}) != 3):
        raise ValueError("非预期京东历史回执")
    values = []
    for row in rows:
        pid, title = row["product_id"], row["title"]
        if (not re.fullmatch(r"[0-9]{1,32}", pid) or product_identity(row["product_url"]) != ("jd", pid)
                or not re.fullmatch(r"[一-鿿a-zA-Z0-9 ]{1,180}", title)
                or "保温杯" not in title or "500ml" not in title.lower()
                or any(row.get(k) is not None for k in ("price", "currentPrice", "promotion", "sales"))):
            raise ValueError("商品标识、标题或字段与历史样本不符")
        values.append(dict(product_id=pid, title=title, through="2026-11", collected=collected))
    db.execute(dialect_insert(db, candidates).values(values).on_conflict_do_nothing())
    return len(values)


def scope(case):
    return dict(owner=case.owner, store=case.store, sku=case.sku)


def linked(db, case):
    return db.execute(select(links).filter_by(**scope(case))).all()


def watch_matches(row, pid):
    return (row is not None and row.platform == "jd" and row.product_id == pid
            and row.store in ("", STORE))


def cutoff_day(db):
    cursor = db.execute(select(clock)).one()
    return cursor.through if cursor.mode == "accelerated" else datetime.now(SHANGHAI).date()


def available(db):
    return select(candidates).where(candidates.c.collected <= cutoff_day(db))


def report(db, case, source, *, only_linked=False, brief=False):
    attached = {item.product_id: item for item in linked(db, case)}
    lines = []
    for item in db.execute(available(db).order_by(candidates.c.product_id)):
        pid = item.product_id
        link = attached.get(pid)
        if only_linked and not link:
            continue
        if link and watch_matches(db.get(Watch, link.watch_id), pid):
            source.setdefault("jd_links", []).append([link.watch_id, pid])
            status = f"已关联，解除请回复“解除关联京东商品 {pid} #{case.id}”"
        elif link:
            status = f"关注已失效，清理请回复“解除关联京东商品 {pid} #{case.id}”"
        else:
            status = f"未关联，可回复“确认关注并关联京东商品 {pid} #{case.id}”"
        if brief:
            status = status.split("，")[0]
        attempt = db.execute(select(attempts).filter_by(product_id=pid).where(
            attempts.c.checked <= cutoff_day(db))).first()
        if attempt:
            reason = "报价变更，未启动" if attempt.reason == "approval_stale" else "供应商采集失败"
            status = f"{attempt.checked} 详情{reason}，当次未取得价格和促销。{status}"
        lines.append(f"- {item.title} · {item.collected} 采集，数据截至 {item.through}。{status}。")
    if not lines:
        return "该款暂无关联。" if only_linked else "本机没有已核验的京东候选，未联网。"
    return (f"{case.sku} · 调查 #{case.id}。KlearData 京东历史搜索，"
            "结果截断。仅为线索，未核实同款同色、同期到手价、促销或销量。"
            "新增关注默认暂停采集，已有关注状态不变。关联不会调价。\n\n" + "\n".join(lines))


def change(db, case, day, match, source):
    action, pid, case_id = match.groups()
    if str(case.id) != case_id or case.store != STORE or case.platform != "jd":
        return "调查不匹配，未修改。"
    item = db.execute(available(db).filter_by(product_id=pid)).first()
    if not item:
        return "未找到本机候选，未修改。"
    key = dict(**scope(case), product_id=pid)
    if action == "解除关联":
        db.execute(delete(links).filter_by(**key))
        return f"{case.sku} 已解除该商品关联，独立关注和采集状态不变。"
    prior = db.execute(select(links).filter_by(**key)).first()
    if prior and not watch_matches(db.get(Watch, prior.watch_id), pid):
        return "原关注已失效，请先解除关联。"
    db.execute(dialect_insert(db, Watch).values(
        platform="jd", product_id=pid, name=item.title, url=WATCH_PRODUCT_URLS["jd"].format(pid),
        product_type="保温杯", active=False, store=STORE).on_conflict_do_nothing())
    watch = db.scalar(select(Watch).filter_by(platform="jd", product_id=pid).with_for_update())
    if not watch_matches(watch, pid):
        return "该关注不在当前店铺范围，未关联。"
    db.execute(dialect_insert(db, links).values(**key, watch_id=watch.id, case_id=case.id,
                                                confirmed=day).on_conflict_do_nothing())
    source["jd_links"] = [[watch.id, pid]]
    return (f"{case.sku} 已关联京东商品 {pid}，关注列表可查看。未发起采集或调价。"
            "历史样本缺少同期可比价，不能据此归因。")

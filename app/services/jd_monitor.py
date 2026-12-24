"""京东调查只读本机已保存的快照。不会因缺数发起采集。"""
from datetime import UTC, timedelta
from decimal import Decimal, InvalidOperation
import re

from sqlalchemy import select

from app.db.models import Watch, WatchSnapshot
from app.services.competitors import local_day_bounds, SHANGHAI
from app.services.jd_market import candidates, linked, watch_matches, available


def quote(row, sku):
    """区分展示价和可比价。仅明确标明规格、单件口径和无活动时比较。"""
    data = row.data
    try:
        price = Decimal(str(data.get("price")))
    except InvalidOperation:
        price = None
    if price is None or not price.is_finite() or not 0 < price <= 999999999 or price.as_tuple().exponent < -2:
        return None, "价格缺失或异常"
    _, capacity, color = sku.split("-")
    title = str(data.get("title") or "")
    sizes = re.findall(r"([0-9]+)\s*ml", title.lower())
    colors = re.findall(r"(黑|白|蓝|红|绿|粉|灰|紫|黄|橙|银|金)色", title)
    if (sizes != [capacity[:-2]] or colors != [color] or data.get("sku_summary")
            or "保温杯" not in title):
        return price, "容量、颜色或款式未匹配"
    if not data.get("promotion"):
        return price, "促销条件未知"
    if data["promotion"] != "无活动":
        return price, "有促销或券门槛，单件到手价未核实"
    if row.source not in ("simulation", "mcp") or data.get("price_basis") != "single_item_cny":
        return price, "单件人民币价格口径未核实"
    return price, ""


def snapshot_day(row):
    return row.captured_at.replace(tzinfo=UTC).astimezone(SHANGHAI).date()


def describe(case, day, current, previous):
    when = snapshot_day(current)
    price, blocker = quote(current, case.sku)
    amount = f"展示价 {price:.2f} 元" if price else "价格未取得"
    promo = current.data.get("promotion")
    condition = "促销未知" if not promo else "无活动" if promo == "无活动" else "有促销信息，条件待核"
    origin = "模拟快照" if current.source == "simulation" else "本地关注快照"
    prefix = f"{origin} {when}，{amount}，{condition}。"
    if when != day:
        return prefix + "当日缺报，旧价不可代替当日价格。"
    if blocker:
        return prefix + blocker + "，仅作线索。"
    if not previous or snapshot_day(previous) != day - timedelta(days=1):
        return prefix + "缺少前一日可比快照。"
    prior, prior_blocker = quote(previous, case.sku)
    if prior_blocker or current.source != previous.source:
        return prefix + "前一日规格、来源或活动口径不可比。"
    return (prefix + f"同一商品前一日 {prior:.2f} 元，变化 {price - prior:+.2f} 元。"
            "仅反映关联商品的价格变化，不能认定为掉单原因。")


def monitor(db, case, day, source):
    start, end = local_day_bounds(day)
    lines, versions = [], {}
    items = linked(db, case)
    if not items:
        return "暂无有效关联，请先查看京东候选。", versions
    allowed = set(db.scalars(available(db).with_only_columns(candidates.c.product_id)))
    for link in sorted(items, key=lambda x: x.watch_id):
        watch = db.get(Watch, link.watch_id)
        if (link.product_id not in allowed or link.confirmed > day
                or not watch_matches(watch, link.product_id)):
            continue
        source.setdefault("jd_links", []).append([watch.id, link.product_id])
        query = select(WatchSnapshot).filter_by(watch_id=watch.id).order_by(
            WatchSnapshot.captured_at.desc(), WatchSnapshot.id.desc()).limit(1)
        current = db.scalar(query.where(WatchSnapshot.captured_at < end))
        label = f"京东商品 {link.product_id}（{'关注中' if watch.active else '已暂停采集'}）"
        if not current:
            lines.append(label + "暂无详情快照，价格、促销未知。")
            versions[str(watch.id)] = [None]
            continue
        previous = db.scalar(query.where(WatchSnapshot.captured_at < start)) if snapshot_day(current) == day else None
        ids = [s.id for s in (current, previous) if s]
        source.setdefault("jd_snapshots", []).extend([[watch.id, sid] for sid in ids])
        versions[str(watch.id)] = [*ids, snapshot_day(current) == day]
        lines.append(label + describe(case, day, current, previous))
    if not lines:
        return "暂无有效关联，请先查看京东候选。", versions
    return f"{case.sku} · 截至 {day} 竞品复盘（未联网）\n\n" + "\n\n".join(lines), versions

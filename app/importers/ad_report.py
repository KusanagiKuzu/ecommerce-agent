"""首版广告报表 CSV 契约。保留源行号和重复行，修订判定交给导入服务。"""
from __future__ import annotations

import csv
import re
from datetime import date, datetime
from decimal import Decimal
from functools import cache
from io import StringIO
from zoneinfo import ZoneInfo, available_timezones

COLUMNS = [
    "store", "account", "site", "timezone", "day", "campaign", "ad_type",
    "window_days", "currency", "level", "object_id", "as_of", "spend",
    "attributed_sales", "clicks", "orders",
]
MAX_ROWS = 1000


@cache
def _zones() -> set[str]:
    return available_timezones()


def _parse_row(row: dict) -> None:
    for key in ("store", "account", "site", "timezone", "campaign", "ad_type", "object_id"):
        value = row[key]
        if not value.isprintable() or not 1 <= len(value) <= 64 or value != value.strip():
            raise ValueError(f"{key} 须为 1 至 64 个可打印字符且无首尾空格")

    if row["level"] not in ("campaign", "product"):
        raise ValueError("level 须为 campaign 或 product")
    if row["level"] == "campaign" and row["object_id"] != row["campaign"]:
        raise ValueError("活动级报表的 object_id 须与 campaign 一致")
    if not re.fullmatch("[A-Z]{3}", row["currency"]):
        raise ValueError("currency 须为三个大写英文字母")

    for key in ("clicks", "orders", "window_days"):
        raw = row[key]
        if not re.fullmatch("[0-9]{1,10}", raw) or int(raw) > 2_147_483_647:
            raise ValueError(f"{key} 须为非负 32 位整数")
        row[key] = int(raw)
    if not 1 <= row["window_days"] <= 90:
        raise ValueError("window_days 须为 1 至 90 天")
    for key in ("spend", "attributed_sales"):
        if not re.fullmatch(r"[0-9]{1,13}(?:\.[0-9]{1,2})?", row[key]):
            raise ValueError(f"{key} 须为非负金额，整数最多 13 位，小数最多 2 位")
        row[key] = Decimal(row[key]).quantize(Decimal("0.01"))

    if row["timezone"] not in _zones():
        raise ValueError("timezone 须为有效 IANA 时区")
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", row["day"]):
            raise ValueError
        row["day"] = date.fromisoformat(row["day"])
    except ValueError:
        raise ValueError("day 须为有效经营日 YYYY-MM-DD") from None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", row["as_of"]):
        raise ValueError("as_of 须为 UTC 时间 YYYY-MM-DDTHH:MM:SSZ，可含最多六位小数秒")
    try:
        timestamp = datetime.fromisoformat(row["as_of"])
        local_day = timestamp.astimezone(ZoneInfo(row["timezone"])).date()
    except (ValueError, OverflowError):
        raise ValueError("as_of 超出有效日期时间范围") from None
    if local_day < row["day"]:
        raise ValueError("as_of 在站点时区内不得早于经营日")
    row["as_of"] = timestamp.replace(tzinfo=None)


def parse_report(content: bytes) -> list[dict]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        line = 1 + len(re.findall(rb"\r\n?|\n", exc.object[:exc.start]))
        raise ValueError(f"第 {line} 行：文件须为 UTF-8 编码") from None
    reader = csv.reader(StringIO(text, newline=""), strict=True)
    records = []
    zones = {}
    line = 1
    try:
        if next(reader, None) != COLUMNS:
            raise ValueError("表头字段及顺序须与广告报表模板一致")
        line = 2
        for values in reader:
            if len(records) >= MAX_ROWS:
                raise ValueError(f"每份报表最多 {MAX_ROWS} 行数据")
            if len(values) != len(COLUMNS):
                raise ValueError("列数与表头不一致")
            row = dict(zip(COLUMNS, values), line=line)
            _parse_row(row)
            if records and row["store"] != records[0]["store"]:
                raise ValueError("每份报表仅允许一个店铺")
            if zones.setdefault(row["site"], row["timezone"]) != row["timezone"]:
                raise ValueError("同一站点的时区须一致")
            records.append(row)
            line = reader.line_num + 1
        if not records:
            raise ValueError("报表缺少数据行")
    except csv.Error:
        raise ValueError(f"第 {line} 行：CSV 格式错误") from None
    except ValueError as exc:
        raise ValueError(f"第 {line} 行：{exc}") from None
    return records

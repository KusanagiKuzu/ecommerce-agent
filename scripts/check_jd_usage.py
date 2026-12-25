"""离线核对阶段 7 单个样本与 DeepSeek 小时导出。只输出汇总，不读取聊天或 API 密钥配置。"""
import argparse
import csv
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

LEDGER = Path(__file__).resolve().parents[1] / "local-evaluations" / "jd-p2-usage.sqlite"
MODEL = "deepseek-flash"


def ledger_hours(path, sample):
    hours = defaultdict(Counter)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        limit = db.execute("SELECT calls FROM limits WHERE sample=?", (sample,)).fetchone()
        rows = db.execute("SELECT sent,receipt,prompt,completion,hit FROM attempts WHERE sample=?",
                          (sample,)).fetchall()
        if not limit or not rows or len(rows) > limit[0]:
            raise ValueError("样本为空或超限")
        receipts = set()
        for sent, receipt, prompt, completion, hit in rows:
            if not receipt or receipt in receipts:
                raise ValueError("回执缺失或重复，停止核算，禁止补发")
            receipts.add(receipt)
            if (not all(type(n) is int for n in (prompt, completion, hit))
                    or not 0 <= hit <= prompt or not 0 < completion <= 128):
                raise ValueError("回执用量异常")
            hour = datetime.fromisoformat(sent).replace(tzinfo=timezone.utc, minute=0, second=0, microsecond=0)
            hours[hour].update(request_count=1, input_cache_hit_tokens=hit,
                               input_cache_miss_tokens=prompt - hit, output_tokens=completion)
    return hours


def records(archive, prefix):
    files = [f for f in archive.namelist() if f.startswith(prefix + "-") and f.endswith(".csv")]
    if len(files) != 1:
        raise ValueError("缺少唯一的官方明细表")
    with archive.open(files[0]) as stream, TextIOWrapper(stream, encoding="utf-8-sig", newline="") as text:
        for row in csv.DictReader(text):
            if row["model"] != MODEL:
                continue
            start = datetime.fromisoformat(row["start_time_iso"])
            if start.utcoffset() is None or datetime.fromisoformat(row["end_time_iso"]) != start + timedelta(hours=1):
                raise ValueError("需提供带时区的小时报表")
            yield start, row


def reconcile(path, sample, report):
    expected = ledger_hours(path, sample)
    actual = defaultdict(Counter)
    calculated, charged = defaultdict(Decimal), defaultdict(Decimal)
    with ZipFile(report) as archive:
        for hour, row in records(archive, "amount"):
            if hour not in expected:
                continue
            kind, count = row["type"], int(row["amount"])
            if kind not in expected[hour] or count < 0:
                raise ValueError("计费单位或用量异常")
            actual[hour][kind] += count
            price = Decimal(row["price"] or "0")
            if not price.is_finite() or price < 0 or (kind != "request_count" and not row["price"]):
                raise ValueError("费率缺失或异常")
            calculated[hour] += count * price
        for hour, row in records(archive, "cost"):
            if hour not in expected:
                continue
            cost = Decimal(row["cost"])
            if row["currency"] != "CNY" or not cost.is_finite() or cost < 0:
                raise ValueError("账单币种或金额异常")
            charged[hour] += cost
    if actual != expected:
        raise ValueError("小时调用或用量不符，可能有延迟、跨小时或其他消费，不归属本样本")
    if calculated != charged:
        raise ValueError("用量乘单价与扣费不符")
    return [(hour.astimezone(timezone(timedelta(hours=8))), expected[hour], charged[hour])
            for hour in sorted(expected)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", help="样本代号，不含 jd-p2- 前缀")
    parser.add_argument("report", type=Path, help="官方用量 ZIP 文件")
    args = parser.parse_args()
    for hour, counts, cost in reconcile(LEDGER, "jd-p2-" + args.sample, args.report):
        print(hour.isoformat(), dict(counts), "CNY", format(cost.normalize(), "f"))

import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_OPERATING_ROWS = 50_000
ALIASES = {
    "day": ("day", "date", "日期"),
    "store": ("store", "shop", "店铺", "店铺名称"),
    "sku": ("sku", "商品编码", "商家编码"),
    "units": ("units", "units_sold", "销量", "销售件数"),
    "sales": ("sales", "sales_amount", "销售额", "成交金额"),
    "visitors": ("visitors", "traffic", "访客", "访客数", "流量"),
    "orders": ("orders", "订单数", "成交订单数"),
    "refunds": ("refunds", "refund_orders", "退款数", "退款订单数"),
    "stock": ("stock", "available_inventory", "库存", "可售库存"),
    "review": ("review", "reviews", "return_reason", "评价", "评价摘要", "退货原因"),
}
COUNT_FIELDS = {"units", "visitors", "orders", "refunds", "stock"}
FIELD_BY_HEADER = {alias: field for field, aliases in ALIASES.items() for alias in aliases}


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法读取文件编码，请使用 UTF-8 或 GB18030")


def check_zip(data: bytes) -> None:
    with ZipFile(BytesIO(data)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 64 * 1024 * 1024:
            raise ValueError("文件解压后超过 64 MB")


def tabular_sheets(name: str, data: bytes):
    suffix = Path(name).suffix.lower()
    if suffix == ".csv":
        yield "CSV", csv.reader(StringIO(decode_text(data), newline=""), strict=True)
    elif suffix == ".xlsx":
        check_zip(data)
        book = load_workbook(BytesIO(data), read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                sheet.reset_dimensions()
                yield sheet.title, sheet.values
        finally:
            book.close()
    else:
        raise ValueError("经营数据支持 CSV 或 XLSX")


def _cell(value) -> str:
    return "" if value is None else str(value).strip()


def _day(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y年%m月%d日", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(_cell(value), pattern).date()
        except ValueError:
            continue
    raise ValueError("日期格式应为 YYYY-MM-DD")


def _number(value: str, field: str):
    try:
        normalized = value.replace(",", "").replace("，", "")
        if field == "sales":
            normalized = normalized.replace("¥", "").replace("￥", "")
        number = Decimal(normalized)
        if not number.is_finite() or number < 0:
            raise InvalidOperation
        if field == "sales" and number <= Decimal("9999999999999.99"):
            return number.quantize(Decimal("0.01"))
        if field in COUNT_FIELDS and number <= 2_147_483_647 and number == int(number):
            return int(number)
    except InvalidOperation:
        pass
    raise ValueError(f"{field} 不是有效的非负数")


def read_operating_rows(name: str, data: bytes) -> list[dict]:
    merged = {}
    count = 0
    for sheet, rows in tabular_sheets(name, data):
        iterator = enumerate(rows, 1)
        header = next((values for _, values in iterator if any(_cell(v) for v in values)), ())
        if not header:
            continue
        fields = [FIELD_BY_HEADER.get(_cell(value).lower()) for value in header]
        known = [field for field in fields if field]
        required = {"day", "store", "sku"}
        if not required.issubset(known) or not set(known) - required:
            raise ValueError(f"{sheet} 缺少日期、店铺、SKU 或可导入的指标列")
        if len(set(known)) != len(known):
            raise ValueError(f"{sheet} 存在重复的字段列")
        for line, values in iterator:
            if not any(_cell(value) for value in values):
                continue
            count += 1
            if count > MAX_OPERATING_ROWS:
                raise ValueError("单次最多导入 50000 行")
            raw = {field: value for field, value in zip(fields, values) if field}
            try:
                day = _day(raw.get("day"))
                store, sku = _cell(raw.get("store")), _cell(raw.get("sku"))
                if not store or not sku or max(len(store), len(sku)) > 100:
                    raise ValueError("店铺和 SKU 为必填，单项最多 100 个字符")
                row = {"day": day, "store": store, "sku": sku}
                for field in set(raw) - required:
                    value = _cell(raw[field])
                    if value:
                        if field == "review" and len(value) > 5000:
                            raise ValueError("评价摘要最多 5000 个字符")
                        row[field] = value if field == "review" else _number(value, field)
                if set(row) - required:
                    merged.setdefault((day, store, sku), {}).update(row)
            except ValueError as exc:
                raise ValueError(f"{sheet} 第 {line} 行：{exc}") from exc
    if not merged:
        raise ValueError("文件中没有可导入数据")
    return list(merged.values())

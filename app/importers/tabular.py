import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_OPERATING_ROWS = 50_000
MAX_AMOUNT = Decimal("9999999999999.99")
VALID_PLATFORMS = {"taobao", "tmall", "jd", "pdd", "douyin"}
PLATFORM_ALIASES = {
    "taobao": "taobao",
    "淘宝": "taobao",
    "淘宝网": "taobao",
    "tmall": "tmall",
    "天猫": "tmall",
    "天猫商城": "tmall",
    "天猫旗舰店": "tmall",
    "jd": "jd",
    "京东": "jd",
    "京东商城": "jd",
    "京东自营": "jd",
    "pdd": "pdd",
    "pinduoduo": "pdd",
    "拼多多": "pdd",
    "douyin": "douyin",
    "抖音": "douyin",
    "抖音电商": "douyin",
    "抖音小店": "douyin",
    "抖音商城": "douyin",
}
ALIASES = {
    "day": ("day", "date", "日期"),
    "store": ("store", "shop", "店铺", "店铺名称"),
    "sku": ("sku", "商品", "商品名称", "商品名", "款号", "商品编码", "商家编码"),
    "platform": ("platform", "平台", "平台名称", "电商平台"),
    "units": ("units", "units_sold", "销量", "销售件数"),
    "sales": ("sales", "sales_amount", "销售额", "成交金额"),
    "product_cost": ("product_cost", "cost", "商品成本", "货品成本", "成本"),
    "ad_spend": ("ad_spend", "ad_cost", "推广费", "广告费", "直通车花费", "推广花费", "广告花费"),
    "platform_fee": ("platform_fee", "commission", "平台扣点", "平台佣金", "平台服务费", "佣金"),
    "logistics_fee": ("logistics_fee", "shipping_fee", "freight", "物流费", "运费", "快递费"),
    "refund_amount": ("refund_amount", "退款金额", "售后退款", "退款额"),
    "visitors": ("visitors", "traffic", "访客", "访客数", "流量"),
    "orders": ("orders", "订单数", "成交订单数"),
    "refunds": ("refunds", "refund_orders", "退款数", "退款订单数"),
    "stock": ("stock", "available_inventory", "库存", "可售库存"),
    "review": ("review", "reviews", "return_reason", "评价", "评价摘要", "退货原因"),
}
AMOUNT_FIELDS = {
    "sales",
    "product_cost",
    "ad_spend",
    "platform_fee",
    "logistics_fee",
    "refund_amount",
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
        if field in AMOUNT_FIELDS:
            normalized = normalized.replace("¥", "").replace("￥", "").strip()
        number = Decimal(normalized)
        if not number.is_finite() or number < 0:
            raise InvalidOperation
        if field in AMOUNT_FIELDS and number <= MAX_AMOUNT:
            return Decimal("0.00") if number == 0 else number.quantize(Decimal("0.01"))
        if field in COUNT_FIELDS and number <= 2_147_483_647 and number == int(number):
            return int(number)
    except InvalidOperation:
        pass
    raise ValueError(f"{field} 不是有效的非负数")


def _platform(value: str) -> str:
    normalized = PLATFORM_ALIASES.get(value.strip().lower(), "")
    if normalized not in VALID_PLATFORMS:
        raise ValueError(
            f"平台仅支持 天猫/淘宝/京东/拼多多/抖音（或对应英文简写），不支持：{value}"
        )
    return normalized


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
            raise ValueError(f"{sheet} 缺少日期、店铺、商品或可导入的指标列")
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
                    raise ValueError("店铺和商品为必填，单项最多 100 个字符")
                row = {"day": day, "store": store, "sku": sku}
                for field in set(raw) - required:
                    value = _cell(raw[field])
                    if value:
                        if field == "review":
                            if len(value) > 5000:
                                raise ValueError("评价摘要最多 5000 个字符")
                            row[field] = value
                        elif field == "platform":
                            row[field] = _platform(value)
                        else:
                            row[field] = _number(value, field)
                if set(row) - required:
                    merged.setdefault((day, store, sku), {}).update(row)
            except ValueError as exc:
                raise ValueError(f"{sheet} 第 {line} 行：{exc}") from exc
    if not merged:
        raise ValueError("文件中没有可导入数据")
    return list(merged.values())

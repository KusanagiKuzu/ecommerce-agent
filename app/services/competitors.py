import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.db.session import dialect_insert
from app.db.models import Watch, WatchSnapshot, utc_now

SHANGHAI = ZoneInfo("Asia/Shanghai")
WATCH_FIELDS = (
    "price",
    "promotion",
    "main_image",
    "selling_points",
    "title",
    "sales",
    "good_ratio",
    "shop_name",
    "stock",
    "sku_summary",
    "delivery_from",
)


def local_day_bounds(day: date):
    start = datetime.combine(day, time.min, SHANGHAI).astimezone(UTC).replace(tzinfo=None)
    return start, start + timedelta(days=1)


def product_identity(url: str) -> tuple[str, str]:
    url_data = urlsplit(url)
    host = url_data.hostname or ""
    query = parse_qs(url_data.query)
    product_id = query.get("id", [None])[0]
    if url_data.scheme not in {"http", "https"} or url_data.username or url_data.password:
        raise ValueError("请输入有效商品链接")
    if host in {"detail.tmall.com", "chaoshi.detail.tmall.com", "detail.tmall.hk"}:
        platform = "tmall"
    elif host == "item.taobao.com":
        platform = "taobao"
    elif host in {"item.jd.com", "item.m.jd.com"}:
        platform = "jd"
        product_id = url_data.path.rsplit("/", 1)[-1].split(".")[0]
    elif host in {"haohuo.jinritemai.com", "haohuo.douyin.com", "www.douyin.com"}:
        platform = "douyin"
        found = re.search(r"/(?:product(?:/detail)?|views/product/item2)/(\d+)", url_data.path)
        product_id = (found[1] if found else None) or query.get("product_id", [product_id])[0]
    else:
        raise ValueError("支持天猫、淘宝、京东和抖音商城标准商品链接")
    if not product_id or not re.fullmatch(r"\d{1,100}", product_id):
        raise ValueError("商品链接中缺少商品 ID")
    return platform, product_id


WATCH_PRODUCT_URLS = {
    "jd": "https://item.jd.com/{}.html",
    "tmall": "https://detail.tmall.com/item.htm?id={}",
    "taobao": "https://item.taobao.com/item.htm?id={}",
    "douyin": "https://haohuo.jinritemai.com/views/product/item2?id={}",
}


def save_watch(db, *, platform, product_id, **fields):
    statement = dialect_insert(db, Watch).values(
        **fields, platform=platform, product_id=product_id, active=True
    )
    result = db.execute(statement.on_conflict_do_nothing(index_elements=["platform", "product_id"]))
    row = db.scalar(select(Watch).filter_by(platform=platform, product_id=product_id))
    db.commit()
    return row, result.rowcount == 0


def watch_search_items(platform, payload):
    from app.integrations.kleardata import native_records

    def value(row, keys, limit):
        return next((row[key].strip()[:limit] for key in keys
                     if isinstance(row.get(key), str) and row[key].strip()), "")

    items = {}
    pending = list(reversed(native_records(payload)))
    while pending and len(items) < 10:
        row = pending.pop()
        for key in (
            "item",
            "product",
            "data",
            "result",
            "products",
            "items",
            "resultList",
            "source_data",
            "model",
            "itemList",
        ):
            child = row.get(key)
            if isinstance(child, dict):
                pending.append(child)
            elif isinstance(child, list):
                pending.extend(reversed([item for item in child if isinstance(item, dict)]))
        keys = ("sku_id", "skuId", "sku", "product_id") if platform == "jd" else (
            "product_id", "item_id", "itemId", "num_iid", "goods_id", "goodsId",
        )
        sku = next((str(row[key]) for key in keys
                    if type(row.get(key)) in {str, int} and re.fullmatch(r"[0-9]{1,100}", str(row[key]))), None)
        actual_platform = platform
        url = value(row, ("product_url", "item_url", "url", "link", "detail_url"), 1000)
        if url:
            try:
                found_platform, found_sku = product_identity(url)
            except ValueError:
                pass
            else:
                if found_platform != platform and {found_platform, platform} != {"taobao", "tmall"}:
                    continue
                if not sku or sku == found_sku:
                    actual_platform, sku = found_platform, found_sku
        if sku is None:
            continue
        price_val = row.get("price")
        if price_val is None and isinstance(row.get("price_info"), dict):
            price_val = row["price_info"].get("price")
        if price_val is None and isinstance(row.get("priceFen"), (int, float)) and row["priceFen"] > 0:
            price_val = round(float(row["priceFen"]) / 100.0, 2)
        shop_val = value(row, ("shopName", "shop_name", "shop", "nick"), 120)
        if not shop_val and isinstance(row.get("shop_info"), dict):
            shop_val = value(row["shop_info"], ("shop_name", "wangwang"), 120)
        items.setdefault((actual_platform, sku), {
            "platform": actual_platform,
            "sku": sku,
            "url": WATCH_PRODUCT_URLS[actual_platform].format(sku),
            "name": value(row, ("title", "itemName", "product_title", "product_name", "name"), 180) or f"商品 {sku}",
            "product_type": value(row, ("category_l3", "category_l2", "category_l1", "category_name"), 120),
            **({"price": price_val} if price_val not in (None, "") else {}),
            **({"shop": shop_val} if shop_val else {}),
        })
    return list(items.values())


def _clean_image(value: str) -> str:
    raw = str(value or "").strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme in {"http", "https"} and parsed.netloc and not parsed.username:
        return raw[:1000]
    return ""


def snapshot_data(fields: dict) -> dict:
    result = {}
    for key in WATCH_FIELDS:
        value = fields.get(key)
        if value is None:
            continue
        if key == "main_image":
            value = _clean_image(str(value))
        elif key == "price":
            try:
                amount = Decimal(str(value).strip())
                if not amount.is_finite() or not 0 <= amount <= Decimal("999999999999.99"):
                    continue
                value = format(amount.quantize(Decimal(".01")), "f")
            except InvalidOperation:
                continue
        else:
            value = " ".join(str(value).split())[:1500]
        if value:
            result[key] = value
    return result


def history_items(db, watch_id: int, *, min_time=None, max_time=None, limit: int | None = 100):
    query = select(WatchSnapshot).where(WatchSnapshot.watch_id == watch_id)
    if max_time:
        query = query.where(WatchSnapshot.captured_at < max_time)
    descending = query.order_by(WatchSnapshot.captured_at.desc(), WatchSnapshot.id.desc())
    recent = descending.where(WatchSnapshot.captured_at >= min_time) if min_time else descending
    snapshots = list(reversed(db.scalars(recent.limit(limit)).all()))
    if not snapshots:
        return []
    oldest = snapshots[0]
    previous = {}
    if min_time or len(snapshots) == limit:
        earlier = descending.where(
            (WatchSnapshot.captured_at < oldest.captured_at)
            | ((WatchSnapshot.captured_at == oldest.captured_at) & (WatchSnapshot.id < oldest.id))
        )
        for row in db.scalars(earlier.execution_options(yield_per=100)):
            for field, value in row.data.items():
                previous.setdefault(field, value)
            if len(previous) == len(WATCH_FIELDS):
                break
    output = []
    for item in snapshots:
        changes = {}
        compared_fields = []
        for field, value in item.data.items():
            before = previous.get(field)
            # Ignore volatile URL queries used by image CDNs.
            identity = lambda url: urlunsplit((*urlsplit(url)[:3], "", ""))
            different = before != value
            if field == "main_image" and before:
                different = identity(before) != identity(value)
            if before is not None:
                compared_fields.append(field)
                if different:
                    changes[field] = {"before": before, "after": value}
            previous[field] = value
        output.append({
            "id": item.id, "captured_at": item.captured_at, "source": item.source,
            "fields": item.data, "changes": changes, "compared_fields": compared_fields,
        })
    return list(reversed(output))


def group_changes(db, *, product_type, days, include_evidence=False):
    end = utc_now()
    start = end - timedelta(days=days)
    query = select(Watch).order_by(Watch.product_type, Watch.id)
    if product_type:
        query = query.where(Watch.product_type == product_type)

    def counts():
        return {"tracked": 0, "observed": 0, "compared": 0, "changed": 0,
                "fields": dict.fromkeys(WATCH_FIELDS, 0)}

    groups = {}
    totals = counts()
    evidence = []
    for watch in db.scalars(query):
        key = watch.product_type
        if key not in groups:
            groups[key] = {"product_type": key, **counts()}
        history = history_items(db, watch.id, min_time=start, max_time=end, limit=None)
        comparable = [item for item in history if item["compared_fields"]]
        changed_fields = {field for item in comparable for field in item["changes"]}
        for stats in (groups[key], totals):
            stats["tracked"] += 1
            stats["observed"] += bool(history)
            stats["compared"] += bool(comparable)
            stats["changed"] += bool(changed_fields)
            for field in changed_fields:
                stats["fields"][field] += 1
        if include_evidence:
            evidence.extend({
                "snapshot_id": item["id"], "captured_at": item["captured_at"].replace(tzinfo=UTC),
                "name": watch.name, "product_type": watch.product_type,
                "source": item["source"], "changes": item["changes"], "compared_fields": item["compared_fields"],
            } for item in comparable)
    report = {
        "days": days, "from": start.replace(tzinfo=UTC), "to": end.replace(tzinfo=UTC),
        "totals": totals, "groups": list(groups.values()),
    }
    if include_evidence:
        evidence.sort(key=lambda item: (bool(item["changes"]), item["captured_at"], item["snapshot_id"]), reverse=True)
        report.update(evidence=evidence[:25], comparable_snapshots=len(evidence))
    return report


def _nested_dict(obj: dict, *path: str) -> dict:
    cur: object = obj
    for key in path:
        if not isinstance(cur, dict):
            return {}
        cur = cur.get(key)
    return cur if isinstance(cur, dict) else {}


def _douyin_privileges(product: dict, source_data: dict) -> str:
    titles: list[str] = []
    details = _nested_dict(product, "product_privilege", "privilege_info_label").get("privilege_info_detail")
    if isinstance(details, list):
        for entry in details:
            if isinstance(entry, dict) and isinstance(entry.get("title"), str) and entry["title"].strip():
                titles.append(entry["title"].strip())
    if not titles:
        modules = _nested_dict(source_data, "label", "service_module").get("module_list")
        if isinstance(modules, list):
            for mod in modules:
                if not isinstance(mod, dict):
                    continue
                for content_item in _nested_dict(mod, "content").get("content_list") or []:
                    for t_item in _nested_dict(content_item, "content").get("title_list") or []:
                        txt = _nested_dict(t_item, "rich_text", "text").get("text")
                        if isinstance(txt, str) and txt.strip() and txt.strip() not in titles:
                            titles.append(txt.strip())
    return "、".join(dict.fromkeys(titles))


def detail_snapshot(payload: dict) -> dict:
    from app.analysis.research import native_detail

    value = native_detail(payload)
    raw_results = payload.get("results") if isinstance(payload, dict) else None
    raw_data = raw_results[0].get("data") if isinstance(raw_results, list) and raw_results and isinstance(raw_results[0], dict) else {}
    if not isinstance(raw_data, dict):
        raw_data = {}
    source_data = value.get("source_data") or raw_data.get("source_data") or {}
    if not isinstance(source_data, dict):
        source_data = {}
    model = _nested_dict(source_data, "model")
    product = _nested_dict(model, "product")
    product_base = _nested_dict(product, "product_base")
    product_sales = _nested_dict(product, "product_sales")
    product_comment = _nested_dict(product, "product_comment")
    shop_base = _nested_dict(model, "shop", "shop_base")

    images = next((node[key] for node in (value, product_base, product, source_data)
                   for key in ("main_imgs", "item_imgs", "images", "main_images", "image_urls", "big_imgs")
                   if node.get(key)), [])
    if isinstance(images, dict) and isinstance(images.get("item_img"), list):
        images = images["item_img"]
    image = images[0] if isinstance(images, list) and images else ""
    if isinstance(image, dict):
        image = image.get("url")
    main_image = (
        value.get("main_image")
        or value.get("pic_url")
        or product_base.get("cover")
        or product_base.get("white_background")
        or image
    )

    price = next((node[key] for node in (value, product_base, product, source_data)
                  for key in ("sale_price", "current_price", "price", "min_price", "discount_price", "market_price")
                  if node.get(key) is not None), None)
    if isinstance(price, dict):
        price = price.get("amount") or price.get("value") or price.get("price")
    if price is None:
        price_info = _nested_dict(source_data, "price_info") or _nested_dict(value, "price_info")
        price = price_info.get("price")

    promotions = value.get("promotion") or value.get("promotions") or value.get("promotion_text")
    if isinstance(promotions, list):
        promotions = "；".join(str(p) for p in promotions if p) or None
    if not promotions and value.get("promotions") == []:
        promotions = "无活动"
    if not promotions and value.get("promotion_price") not in (None, "", price):
        promotions = f"促销价 ¥{value['promotion_price']}"
    if not promotions and value.get("original_price") not in (None, "", price):
        try:
            if Decimal(str(value["original_price"])) > Decimal(str(price)):
                promotions = f"原价 ¥{value['original_price']}，现价 ¥{price}"
        except (InvalidOperation, TypeError):
            pass

    selling_points = (
        value.get("selling_points")
        or value.get("highlights")
        or value.get("subtitle")
        or _douyin_privileges(product, source_data)
    )
    if isinstance(selling_points, list):
        selling_points = "、".join(str(x).strip() for x in selling_points if str(x).strip())
    # 若平台详情未单独返回 selling_points，但有丰富的品牌/规格参数，提取前几项核心卖点摘要
    if not selling_points and isinstance(value.get("props"), list) and value["props"]:
        prop_parts = []
        has_brand_prop = False
        for p in value["props"][:6]:
            if isinstance(p, dict) and p.get("name") and p.get("value"):
                name_str = str(p["name"]).strip()
                if name_str in {"品牌", "Brand", "brand"}:
                    has_brand_prop = True
                prop_parts.append(f"{name_str}：{p['value']}")
        if not has_brand_prop and value.get("brand"):
            prop_parts.insert(0, f"品牌：{str(value['brand']).strip()}")
        if prop_parts:
            selling_points = "；".join(prop_parts)

    sales_val = next((node[key] for node in (product_sales, value, product)
                      for key in ("total_sales", "sell_num", "sales", "monthly_sales", "total_sold")
                      if node.get(key) not in (None, "", 0, "0")), None)
    sales = f"已售 {sales_val} 件" if sales_val is not None else None

    # 提取参考库存
    stock_val = value.get("stock")
    stock = None
    if stock_val not in (None, ""):
        try:
            stock_num = int(float(str(stock_val).strip()))
            if stock_num >= 0:
                stock = str(stock_num)
        except (TypeError, ValueError):
            stock = str(stock_val).strip()

    # 提取多款式数量与价格区间摘要（如「12 个款式（¥18.60–¥33.90）」）
    sku_summary = None
    skus = value.get("skus")
    if isinstance(skus, list) and skus:
        valid_skus = [s for s in skus if isinstance(s, dict)]
        if valid_skus:
            sku_prices: list[Decimal] = []
            for s in valid_skus:
                raw_p = s.get("sale_price") if s.get("sale_price") not in (None, "") else s.get("price")
                if raw_p not in (None, ""):
                    try:
                        amt = Decimal(str(raw_p).strip())
                        if amt.is_finite() and amt >= 0:
                            sku_prices.append(amt.quantize(Decimal(".01")))
                    except InvalidOperation:
                        pass
            if sku_prices:
                lo, hi = min(sku_prices), max(sku_prices)
                if hi > lo:
                    sku_summary = f"{len(valid_skus)} 个款式（¥{lo}–¥{hi}）"
                else:
                    sku_summary = f"{len(valid_skus)} 个款式（¥{lo}）"
            else:
                sku_summary = f"{len(valid_skus)} 个款式"

    delivery_from = str(value.get("delivery_from") or "").strip() or None

    ratio_val = (
        _nested_dict(product_comment, "comment_label").get("good_ratio")
        or product_comment.get("good_ratio")
        or value.get("good_ratio")
    )
    good_ratio = None
    if ratio_val not in (None, ""):
        ratio_text = str(ratio_val).strip()
        good_ratio = ratio_text if ratio_text.endswith("%") else f"{ratio_text}%"

    shop_name = (
        shop_base.get("shop_name")
        or value.get("shop_name")
        or _nested_dict(source_data, "shop_info").get("shop_name")
        or _nested_dict(source_data, "seller_info").get("shop_name")
        or value.get("seller_name")
        or _nested_dict(value, "shop").get("name")
    )

    fields = snapshot_data({
        "title": value.get("title") or product_base.get("title") or value.get("name") or value.get("product_title"),
        "price": price,
        "main_image": main_image,
        "promotion": promotions,
        "selling_points": selling_points,
        "sales": sales,
        "good_ratio": good_ratio,
        "shop_name": shop_name,
        "stock": stock,
        "sku_summary": sku_summary,
        "delivery_from": delivery_from,
    })
    # 价格字段可能来自最低价或划线价，禁止仅凭数值认定单件价。
    if (fields.get("price") and value.get("price_basis") == "single_item_cny"
            and value.get("current_price") == price and not value.get("skus")):
        fields["price_basis"] = "single_item_cny"
        if value.get("price_stage") == "before_promotion":
            fields["price_stage"] = "before_promotion"
    return fields

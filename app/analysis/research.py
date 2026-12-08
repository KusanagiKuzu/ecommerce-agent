import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from app.agents.llm import EVIDENCE_RULES, ModelError
from app.integrations.kleardata import DETAIL_OPERATIONS, REVIEW_OPERATIONS, SALES_DATASETS, native_records, records
from app.metrics.calculator import growth, ratio
from app.services.competitors import SHANGHAI

def _month_span(start: str | None, end: str | None, default: int = 2) -> int:
    if not start or not end:
        return default
    sy, sm = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    return max(1, min(24, (ey - sy) * 12 + (em - sm) + 1))


def build_query(body):
    """构建默认控制在 20~70 积分以内的低成本均衡查询规格（保核心趋势与代表样本，精简扫描跨度）。"""
    kind, platform = body.kind, body.platform
    if kind in {"monthly", "ranking", "categories"}:
        if platform not in SALES_DATASETS:
            raise ValueError("月度销量接口覆盖天猫、京东和抖音")
        if kind == "categories":
            return (
                "search_values",
                {"dataset": platform, "field": body.field, "kw": body.keyword, "limit": 12},
                None,
                None,
            )
        if not body.scope:
            raise ValueError("请先填写「类目名称」；不知道怎么填时，点击「帮我查类目」按钮查出后点选即可自动填入")
        start, end = body.start, body.end
        if bool(start) != bool(end) or (start and start > end):
            raise ValueError("起止月份需成对填写，且结束月份不得早于开始月份")
        months = _month_span(start, end, default=2 if kind == "monthly" else 1)
        default_time = {"last_complete_months": 2} if kind == "monthly" else {"last_complete_months": 1}
        inputs = {
            "dataset": platform,
            "metrics": ["units", "gmv"],
            "time": {"start": start, "end": end} if start else default_time,
            "filters": [{"field": body.field, "op": "eq", "value": body.scope}],
            "group_by": ["month"] if kind == "monthly" else ["product_id"],
            # 月度默认近 2 个完整月（支持环比，约 67 积分），榜单默认近 1 个完整月 Top 5（约 45 积分）
            "limit": months if kind == "monthly" else 5,
        }
        if kind == "ranking":
            inputs["order_by"] = [{"field": "units", "dir": "desc"}]
        return "query_metrics", inputs, None, None
    if kind == "social":
        if platform not in {"xhs", "douyin"}:
            raise ValueError("可以查询小红书和抖音的讨论样本")
        extra_run = None
        if body.include_details:
            extra_run = {
                "include_details": True,
                "max_detail_items": 8,
                "include_comments": True,
                "max_comment_items": 8,
            }
        if platform == "xhs":
            return "social.xhs.note.search", {"query": body.keyword}, 1, extra_run
        inputs = {
            "platform": platform,
            "query": body.keyword,
            "pages": 1,
            "include_details": body.include_details,
            "include_comments": body.include_details,
        }
        if body.include_details:
            inputs["detail_item_limit"] = 8
            inputs["max_comments"] = 30
        return "search_social_content", inputs, 1, extra_run
    if not body.product_id:
        raise ValueError("请填写该平台的商品 ID")
    if kind == "detail" and platform in DETAIL_OPERATIONS:
        return DETAIL_OPERATIONS[platform], {"item_id": body.product_id}, None, None
    if kind == "reviews" and platform in REVIEW_OPERATIONS:
        key = "sku_id" if platform == "jd" else "product_id"
        return REVIEW_OPERATIONS[platform], {key: body.product_id}, body.page, None
    raise ValueError("此平台暂缺相应接口")


def compact_fallback_query(body, operation: str, inputs: dict, extra_run: dict | None):
    """当默认规格在大类目下仍轻微超出 100 积分时，自动缩减次要明细量以优先保住核心范围。"""
    if body.start or body.end:
        return None
    if body.kind == "ranking":
        # 大类目下榜单自动精简为近 1 个完整月仅查核心销量 Top 5，大幅降低扫描与交付成本
        if inputs.get("metrics") == ["units", "gmv"]:
            return {**inputs, "metrics": ["units"], "time": {"last_complete_months": 1}, "limit": 5}, extra_run
    if body.kind == "monthly":
        # 月度趋势保留 2 个月跨度以支持环比，仅查核心销量列（省去一半扫描与交付权重）
        if inputs.get("metrics") == ["units", "gmv"]:
            return {**inputs, "metrics": ["units"], "limit": 2}, extra_run
    if body.kind == "social" and body.include_details:
        # 仍保留 20 篇帖子搜索样本，将详情与评论精选数从 8 篇微调至 5 篇（约 55 积分）
        next_inputs = (
            dict(inputs)
            if operation == "social.xhs.note.search"
            else {**inputs, "detail_item_limit": 5, "max_comments": 20}
        )
        next_extra = {
            **(extra_run or {}),
            "include_details": True,
            "max_detail_items": 5,
            "include_comments": True,
            "max_comment_items": 5,
        }
        return next_inputs, next_extra
    return None


def _number(value):
    try:
        if value is None or isinstance(value, bool):
            return None
        number = Decimal(str(value).replace(",", ""))
        return number if number.is_finite() and number >= 0 else None
    except InvalidOperation:
        return None


def _month(value):
    if isinstance(value, str) and re.match(r"^\d{4}-\d{2}(?:$|[-T ])", value):
        return value[:7]
    if isinstance(value, (int, str)) and str(value).isdigit():
        try:
            stamp = int(value)
            if stamp > 100_000_000_000:
                stamp /= 1000
            if stamp > 1_000_000_000:
                return datetime.fromtimestamp(stamp, UTC).astimezone(SHANGHAI).strftime("%Y-%m")
        except (ValueError, OverflowError, OSError):
            pass
    return None


def _consecutive(previous, current):
    year, month = map(int, previous.split("-"))
    return current == f"{year + (month == 12):04d}-{month % 12 + 1:02d}"


def monthly_series(rows):
    grouped = {}
    for row in rows:
        date = _month(row.get("month"))
        if date:
            units = _number(row.get("units"))
            gmv = _number(row.get("gmv"))
            asp = _number(row.get("asp"))
            if asp is None and units and units > 0 and gmv is not None:
                asp = (gmv / units).quantize(Decimal("0.01"))
            grouped[date] = {
                "month": date,
                "units": units,
                "gmv": gmv,
                "asp": asp,
            }
    points = [grouped[month] for month in sorted(grouped)]
    for index, point in enumerate(points):
        previous = points[index - 1] if index else None
        comparable = previous and _consecutive(previous["month"], point["month"])
        for field in ("units", "gmv"):
            point[f"{field}_mom"] = growth(point[field], previous[field]) if comparable else None
    known = [item for item in points if item["units"] is not None]
    return {
        "points": points,
        "peak": max(known, key=lambda row: row["units"]) if len(known) > 1 else None,
        "low": min(known, key=lambda row: row["units"]) if len(known) > 1 else None,
    }


def product_price_bands(rows):
    brackets = [(50, "¥0–49.99"), (100, "¥50–99.99"), (200, "¥100–199.99"), (500, "¥200–499.99")]
    counts = Counter()
    for row in rows:
        units, sales = _number(row.get("units")), _number(row.get("gmv"))
        if units and sales is not None:
            average = sales / units
            band = next((label for upper, label in brackets if average < upper), "¥500 及以上")
            counts[band] += 1
    total = sum(counts.values())
    return [
        {"band": label, "products": counts[label], "share": ratio(counts[label], total)}
        for label in [*(label for _, label in brackets), "¥500 及以上"] if counts[label]
    ]


def social_posts(payload):
    found = {}
    pending = list(reversed(records(payload)))
    while pending:
        item = pending.pop()
        for key in (
            "post",
            "content",
            "note",
            "video",
            "normalized",
            "data",
            "source_data",
            "aweme_info",
            "note_card",
            "model",
            "item",
            "result",
        ):
            child = item.get(key)
            if isinstance(child, dict):
                pending.append(child)
        for key in ("items", "notes", "videos", "posts", "data", "aweme_list", "list", "results", "records"):
            children = item.get(key)
            if isinstance(children, list):
                pending.extend(child for child in children if isinstance(child, dict))
        extended = item.get("extended_data") if isinstance(item.get("extended_data"), dict) else {}
        identity = next(
            (
                node[key]
                for key in ("note_id", "aweme_id", "video_id", "content_id", "content_ref", "url", "id")
                for node in (item, extended)
                if isinstance(node.get(key), (str, int)) and str(node.get(key)).strip()
            ),
            None,
        )
        if not identity or "comment_id" in item:
            continue
        title = item.get("title") or item.get("display_title") or ""
        text = item.get("text") or item.get("desc") or item.get("description") or item.get("content")
        if not isinstance(title, str) or (not title and not isinstance(text, str)):
            continue
        published = next(
            (
                node[key]
                for node in (item, extended)
                for key in ("published_at", "publish_time", "create_time", "created_at", "publish_date")
                if node.get(key)
            ),
            None,
        )
        engagement = item.get("engagement") if isinstance(item.get("engagement"), dict) else {}
        metrics = item.get("metrics") or item.get("statistics") or item.get("interact_info") or {}
        if not isinstance(metrics, dict):
            metrics = {}
        comments = next(
            (
                _number(node[key])
                for node in (engagement, metrics, item)
                for key in ("comment_count", "comments_count", "comments")
                if key in node and not isinstance(node[key], list) and _number(node[key]) is not None
            ),
            None,
        )
        likes = next(
            (
                _number(node[key])
                for node in (engagement, metrics, item)
                for key in ("like_count", "liked_count", "digg_count", "likes")
                if key in node and _number(node[key]) is not None
            ),
            None,
        )
        saves = next(
            (
                _number(node[key])
                for node in (engagement, metrics, item)
                for key in ("saves", "collect_count", "collected_count", "favorites", "favorite_count")
                if key in node and _number(node[key]) is not None
            ),
            None,
        )
        shares = next(
            (
                _number(node[key])
                for node in (engagement, metrics, item)
                for key in ("shares", "share_count", "forwards")
                if key in node and _number(node[key]) is not None
            ),
            None,
        )
        raw_author = item.get("author") or item.get("user") or extended.get("author")
        if isinstance(raw_author, dict):
            author = str(
                raw_author.get("nickname")
                or raw_author.get("name")
                or raw_author.get("user_name")
                or ""
            ).strip()
        elif isinstance(raw_author, str):
            author = raw_author.strip()
        else:
            author = str(item.get("nickname") or item.get("author_name") or "").strip()

        raw_comments = []
        for ckey in ("comments", "comment_list", "comments_list", "top_comments", "first_comments"):
            cand = item.get(ckey) or extended.get(ckey)
            if isinstance(cand, list) and cand:
                raw_comments = cand
                break
        comment_items = []
        for entry in raw_comments[:20]:
            if isinstance(entry, dict):
                c_text = (
                    entry.get("content")
                    or entry.get("text")
                    or entry.get("comment")
                    or ""
                )
                c_user = entry.get("user") if isinstance(entry.get("user"), dict) else (
                    entry.get("user_info") if isinstance(entry.get("user_info"), dict) else {}
                )
                c_author = (
                    entry.get("author")
                    or entry.get("user_name")
                    or entry.get("nickname")
                    or c_user.get("nickname")
                    or c_user.get("name")
                    or ""
                )
                c_likes = next(
                    (
                        _number(entry[lk])
                        for lk in ("likes", "like_count", "liked_count", "digg_count")
                        if lk in entry and _number(entry[lk]) is not None
                    ),
                    None,
                )
                if isinstance(c_text, str) and c_text.strip():
                    comment_items.append(
                        {
                            "author": str(c_author).strip(),
                            "text": c_text.strip()[:400],
                            "likes": c_likes,
                        }
                    )
            elif isinstance(entry, str) and entry.strip():
                comment_items.append({"author": "", "text": entry.strip()[:400], "likes": None})

        post_url = item.get("url") or item.get("share_url") or extended.get("url")
        if not post_url:
            note_id = item.get("note_id") or extended.get("note_id")
            aweme_id = item.get("aweme_id") or item.get("video_id") or extended.get("video_id")
            if item.get("platform") == "xhs" and note_id:
                post_url = f"https://www.xiaohongshu.com/explore/{note_id}"
            elif item.get("platform") == "douyin" and aweme_id:
                post_url = f"https://www.douyin.com/video/{aweme_id}"

        post = {
            "id": str(identity),
            "url": post_url,
            "author": author[:80],
            "title": title[:300],
            "text": text[:1500] if isinstance(text, str) else "",
            "month": _month(published),
            "comments": comments,
            "likes": likes,
            "saves": saves,
            "shares": shares,
            "comment_items": comment_items,
        }
        existing = found.get(str(identity))
        if existing:
            for key, value in post.items():
                if key == "comment_items":
                    if not existing.get("comment_items") and value:
                        existing["comment_items"] = value
                elif existing.get(key) in (None, "") and value not in (None, ""):
                    existing[key] = value
        else:
            found[str(identity)] = post
    return list(found.values())


def discussion_series(posts, keyword):
    counts = defaultdict(Counter)
    terms = defaultdict(Counter)
    for post in posts:
        month = post["month"]
        if not month:
            continue
        counts[month]["posts"] += 1
        if post["comments"] is not None:
            counts[month]["comment_total"] += post["comments"]
            counts[month]["posts_with_comments_metric"] += 1
        if post["likes"] is not None:
            counts[month]["likes_total"] += post["likes"]
        tags = re.findall(r"#([^#\s，。！？\[\]]{2,32})", post["title"] + " " + post["text"])
        terms[month].update({tag.rstrip("#") for tag in tags if tag != keyword})
    months = sorted(counts)
    trends = []
    term_growth = []
    for index, month in enumerate(months):
        previous = months[index - 1] if index and _consecutive(months[index - 1], month) else None
        current = counts[month]
        trends.append({
            "month": month, **current,
            "posts_mom": growth(current["posts"], counts[previous]["posts"]) if previous else None,
        })
        for term, n in terms[month].most_common(30):
            prior = terms[previous][term] if previous else None
            term_growth.append({
                "month": month, "term": term, "count": n, "previous_count": prior,
                "mom": growth(n, prior) if prior else None,
            })
    return {
        "sample_posts": len(posts), "undated_posts": sum(post["month"] is None for post in posts),
        "months": trends, "terms": term_growth[-90:],
    }


def native_detail(payload):
    rows = native_records(payload)
    if not rows:
        return {}
    raw = dict(rows[0])
    source_data = raw.get("source_data") if isinstance(raw.get("source_data"), dict) else {}
    extended_data = raw.get("extended_data") if isinstance(raw.get("extended_data"), dict) else {}
    # 合并底层 source_data / extended_data，确保京东/淘宝/抖音各平台的价格、品牌、店铺与规格参数都能完整提取
    product: dict = {}
    for layer in (extended_data, source_data, raw):
        for k, v in layer.items():
            if k in {"source_data", "extended_data", "comments"}:
                continue
            if v not in (None, "", [], {}):
                product[k] = v

    model = raw.get("model") if isinstance(raw.get("model"), dict) else source_data.get("model")
    if isinstance(model, dict):
        if isinstance(model.get("product"), dict):
            nested = model["product"]
            for k, v in nested.items():
                if v not in (None, "", [], {}) and not product.get(k):
                    product[k] = v
            if isinstance(nested.get("product_base"), dict):
                for k, v in nested["product_base"].items():
                    if v not in (None, "", [], {}) and not product.get(k):
                        product[k] = v
        if isinstance(model.get("shop"), dict) and not product.get("shop_name"):
            shop_name = model["shop"].get("shop_name") or model["shop"].get("name")
            if shop_name:
                product["shop_name"] = shop_name
        if isinstance(model.get("comment"), dict) and not product.get("good_ratio"):
            ratio_val = model["comment"].get("good_ratio")
            if ratio_val:
                product["good_ratio"] = ratio_val
        if isinstance(model.get("price"), dict) and not product.get("price"):
            p = model["price"].get("min_price") or model["price"].get("price")
            if p is not None:
                product["price"] = p

    # 先统一将 JD 风格的 skus={"sku": [...]} 归一化为列表，便于后续价格、原价与库存提取复用
    if isinstance(product.get("skus"), dict):
        sku_list = product["skus"].get("sku")
        product["skus"] = sku_list if isinstance(sku_list, list) and sku_list else None

    price_info = product.get("price_info") if isinstance(product.get("price_info"), dict) else {}
    if not product.get("price") and price_info.get("price") not in (None, ""):
        product["price"] = price_info["price"]
    if not product.get("original_price") and price_info.get("origin_price") not in (None, ""):
        product["original_price"] = price_info["origin_price"]
    if isinstance(product.get("skus"), list) and product["skus"]:
        first_sku = next((s for s in product["skus"] if isinstance(s, dict)), None)
        if first_sku:
            if not product.get("price"):
                sku_p = first_sku.get("sale_price") or first_sku.get("price")
                if sku_p not in (None, ""):
                    product["price"] = sku_p
            if not product.get("original_price"):
                sku_orig = first_sku.get("origin_price") or first_sku.get("orginal_price")
                if sku_orig not in (None, ""):
                    product["original_price"] = sku_orig

    if not product.get("shop_name"):
        seller_info = product.get("seller_info") if isinstance(product.get("seller_info"), dict) else {}
        shop_info = product.get("shop_info") if isinstance(product.get("shop_info"), dict) else {}
        shop = (
            seller_info.get("shop_name")
            or seller_info.get("nick")
            or shop_info.get("shop_name")
            or shop_info.get("wangwang")
            or product.get("nick")
            or product.get("shopName")
        )
        if shop:
            product["shop_name"] = str(shop).strip()

    if not product.get("detail_url") and product.get("product_url"):
        product["detail_url"] = product["product_url"]
    if not product.get("product_id") and product.get("item_id"):
        product["product_id"] = str(product["item_id"])
    if not product.get("original_price") and product.get("orginal_price"):
        product["original_price"] = product["orginal_price"]
    if not product.get("stock"):
        if product.get("num") not in (None, ""):
            product["stock"] = product["num"]
        elif isinstance(product.get("skus"), list) and product["skus"]:
            stocks = []
            for s in product["skus"]:
                if not isinstance(s, dict):
                    continue
                raw_st = s.get("stock") if s.get("stock") is not None else s.get("quantity")
                try:
                    if raw_st not in (None, ""):
                        stocks.append(int(float(raw_st)))
                except (TypeError, ValueError):
                    pass
            if stocks:
                product["stock"] = sum(stocks)

    # 统一主图提取（兼容 pic_url、main_imgs、item_imgs.item_img）
    if not product.get("pic_url"):
        main_imgs = product.get("main_imgs")
        item_imgs = product.get("item_imgs")
        if isinstance(main_imgs, list) and main_imgs and isinstance(main_imgs[0], str):
            product["pic_url"] = main_imgs[0]
        elif isinstance(item_imgs, dict) and isinstance(item_imgs.get("item_img"), list) and item_imgs["item_img"]:
            first_img = item_imgs["item_img"][0]
            if isinstance(first_img, dict) and first_img.get("url"):
                product["pic_url"] = first_img["url"]
        elif isinstance(item_imgs, list) and item_imgs:
            first_img = item_imgs[0]
            if isinstance(first_img, dict) and first_img.get("url"):
                product["pic_url"] = first_img["url"]
            elif isinstance(first_img, str):
                product["pic_url"] = first_img
    if isinstance(product.get("pic_url"), str) and product["pic_url"].startswith("//"):
        product["pic_url"] = "https:" + product["pic_url"]

    # 统一规格属性提取（兼容 props、product_props、properties、attributes）
    if not product.get("props") and product.get("product_props"):
        normalized_props = []
        raw_pp = product["product_props"]
        if isinstance(raw_pp, list):
            for entry in raw_pp:
                if isinstance(entry, dict):
                    if "name" in entry and "value" in entry:
                        normalized_props.append({"name": str(entry["name"]), "value": str(entry["value"])})
                    else:
                        for k, v in entry.items():
                            if v not in (None, ""):
                                normalized_props.append({"name": str(k), "value": str(v)})
        if normalized_props:
            product["props"] = normalized_props

    # 若顶层缺品牌但规格参数里包含「品牌」，自动提取出来
    if not product.get("brand") and isinstance(product.get("props"), list):
        for p_item in product["props"]:
            if isinstance(p_item, dict) and str(p_item.get("name") or "").strip() in {"品牌", "Brand", "brand"}:
                if p_item.get("value"):
                    product["brand"] = str(p_item["value"]).strip()
                    break

    # 提取发货地
    delivery = product.get("delivery_info")
    if isinstance(delivery, dict) and isinstance(delivery.get("area_from"), list):
        area = " ".join(str(x).strip() for x in delivery["area_from"] if str(x).strip())
        if area:
            product["delivery_from"] = area

    if not product.get("selling_points"):
        raw_sp = product.get("sell_point") or product.get("selling_point") or product.get("sub_title")
        if isinstance(raw_sp, list):
            parts = [str(x.get("text") or x.get("content") or x).strip() for x in raw_sp if x]
            if parts:
                product["selling_points"] = "；".join(p for p in parts if p)
        elif isinstance(raw_sp, str) and raw_sp.strip():
            product["selling_points"] = raw_sp.strip()
    return product


def research_summary(evidences):
    data = []
    for item in evidences:
        result = item.result or {}
        rows = records(result)
        normalized = rows
        if item.kind == "mcp":
            if isinstance(result.get("dataset_items"), list) and result["dataset_items"]:
                normalized = result["dataset_items"]
            else:
                response = result.get("response", {})
                text_blocks = [
                    block["text"]
                    for block in response.get("content", [])
                    if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
                ]
                structured = response.get("structuredContent")
                if structured and text_blocks:
                    # 保留结构化结果，若文本块里包含额外非重复数据（如 Apify 预览条目）一并保留
                    parsed_extras = []
                    for tb in text_blocks:
                        try:
                            obj = json.loads(tb)
                            if obj != structured:
                                parsed_extras.append(obj)
                        except ValueError:
                            if tb.strip():
                                parsed_extras.append(tb)
                    normalized = (
                        {"summary": structured, "items": parsed_extras}
                        if parsed_extras
                        else structured
                    )
                else:
                    normalized = structured or text_blocks
        elif item.kind == "monthly":
            normalized = monthly_series(rows)
        elif item.kind == "ranking":
            normalized = {"items": rows, "price_bands": product_price_bands(rows)}
        elif item.kind == "social":
            posts = social_posts(result)
            normalized = {
                **discussion_series(posts, item.request["input"]["query"]),
                "posts": sorted(posts, key=lambda post: post["likes"] or 0, reverse=True)[:100],
            }
        elif item.kind == "detail":
            product = native_detail(result)
            keys = (
                "title", "brand", "price", "promotion_price", "original_price",
                "shop_name", "sales", "stock", "good_ratio", "comment_count", "delivery_from",
                "desc", "selling_points", "highlights",
                "props", "properties", "attributes",
                "product_id", "num_iid", "sku", "skus",
                "pic_url", "detail_url",
            )
            normalized = {
                key: product[key]
                for key in keys
                if product.get(key) not in (None, "", [], {})
            }
            for key in ("desc", "selling_points"):
                if isinstance(normalized.get(key), str):
                    normalized[key] = re.sub(r"<[^>]+>", " ", normalized[key])[:2000]
        elif item.kind == "reviews":
            raw_rows = native_records(result)
            expanded_rows = []
            for row in raw_rows:
                unwrapped = None
                src = row.get("source_data") if isinstance(row.get("source_data"), dict) else {}
                for container in (row, src):
                    for list_key in ("items", "comments", "rateList", "reviews", "list", "data"):
                        val = container.get(list_key)
                        if isinstance(val, list) and val and any(isinstance(x, dict) for x in val):
                            unwrapped = [x for x in val if isinstance(x, dict)]
                            break
                    if unwrapped:
                        break
                if unwrapped:
                    expanded_rows.extend(unwrapped)
                elif isinstance(row, dict):
                    expanded_rows.append(row)
            normalized = []
            seen = set()
            for row in expanded_rows:
                src = row.get("source_data") if isinstance(row.get("source_data"), dict) else {}
                content = (
                    row.get("content") or row.get("text") or row.get("feedback")
                    or row.get("rateContent") or row.get("commentData") or row.get("review_content")
                    or row.get("review_text") or row.get("comment") or row.get("body")
                    or src.get("feedback") or src.get("content") or src.get("rateContent")
                )
                identifier = (
                    row.get("reviewId") or row.get("commentId") or row.get("id")
                    or src.get("id") or src.get("rateId") or content
                )
                if not isinstance(content, str) or not content.strip() or str(identifier) in seen:
                    continue
                seen.add(str(identifier))
                rating = next(
                    (
                        node[rk]
                        for node in (row, src)
                        for rk in ("commentScore", "rating", "score", "star", "stars", "grade", "rateScore")
                        if node.get(rk) not in (None, "")
                    ),
                    None,
                )
                review_date = next(
                    (
                        str(node[dk]).strip()
                        for node in (row, src)
                        for dk in ("creationTime", "rateDate", "commentTime", "createTime", "date", "created_at", "gmtCreate")
                        if node.get(dk) not in (None, "")
                    ),
                    "",
                )
                spec_parts = [
                    str(node[sk]).strip()
                    for node in (row, src)
                    for sk in ("auctionSku", "skuName", "sku", "spec", "productColor", "productSize", "referenceName")
                    if isinstance(node.get(sk), str) and node[sk].strip()
                ]
                spec = " / ".join(dict.fromkeys(spec_parts))[:160]
                author = next(
                    (
                        str(node[ak]).strip()
                        for node in (row, src)
                        for ak in ("nickname", "userNick", "displayUserNick", "author", "userName")
                        if isinstance(node.get(ak), str) and node[ak].strip()
                    ),
                    "",
                )
                append_raw = row.get("afterUserComment") or row.get("appendComment") or src.get("appendComment")
                append_text = ""
                if isinstance(append_raw, dict):
                    append_text = str(append_raw.get("content") or append_raw.get("text") or "").strip()[:300]
                elif isinstance(append_raw, str):
                    append_text = append_raw.strip()[:300]
                normalized.append({
                    "id": str(identifier)[:160],
                    "text": content.strip()[:800],
                    "rating": rating,
                    **({"date": review_date[:32]} if review_date else {}),
                    **({"spec": spec} if spec else {}),
                    **({"author": author[:60]} if author else {}),
                    **({"append": append_text} if append_text else {}),
                })
        data.append({
            "ref": f"数据{item.id}", "kind": item.kind, "platform": item.platform,
            "input": item.request["input"], "meta": result.get("meta", {}),
            "state": result.get("state"), "error": result.get("error") or result.get("read_error"),
            "completion": result.get("completion"), "result_truncated": result.get("result_truncated"),
            "data": normalized, **({"source": item.request["source"]} if item.kind == "mcp" else {}),
        })
    return data


def _parse_llm_json(content: str) -> dict:
    raw = str(content or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw).strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(raw[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("invalid research report json")


def development_report(llm, topic, sources):
    samples = {}
    for source in sources:
        if source["kind"] == "detail" and source["data"]:
            samples[source["ref"]] = source["data"]
        elif source["kind"] == "reviews" and isinstance(source["data"], list):
            for index, review in enumerate(source["data"][:45], 1):
                samples[f"{source['ref']}-评{index}"] = review
        elif source["kind"] == "social" and isinstance(source["data"], dict):
            for index, post in enumerate((source["data"].get("posts") or [])[:30], 1):
                samples[f"{source['ref']}-帖{index}"] = post
        elif source["kind"] == "mcp" and source["data"]:
            mcp_data = source["data"]
            if isinstance(mcp_data, list):
                for index, entry in enumerate(mcp_data[:25], 1):
                    samples[f"{source['ref']}-项{index}"] = entry
            elif isinstance(mcp_data, dict):
                if isinstance(mcp_data.get("items"), list) and mcp_data["items"]:
                    for index, entry in enumerate(mcp_data["items"][:25], 1):
                        samples[f"{source['ref']}-项{index}"] = entry
                else:
                    samples[source["ref"]] = mcp_data
    content = llm.generate(
        EVIDENCE_RULES
        + "生成面向电商产品经理和选品运营的中文商品开发洞察文档。返回 JSON 对象，包含两个字段：\n"
        "1) report：结构清晰的 Markdown 报告（包含：核心开发结论、热销卖点与规格工艺机会、买家真实差评痛点与避坑清单、社媒使用场景与种草切入点、新品打磨建议与样本局限）；正文中不要出现任何内部样本编号（如 数据13-评1）。\n"
        "2) themes：数组，每个元素含 group、label、refs（数组，必须精确填写 samples 字典里的原始样本 key，供程序统计占比）。\n"
        "group 仅限：卖点、款式规格、材质工艺、买家痛点、社媒使用场景。严格基于真实样本归类，区分买家评价原话与社媒讨论感受。",
        {"topic": topic, "samples": samples, "context": sources},
        structured=True,
    )
    try:
        answer = _parse_llm_json(content)
        report, themes = answer["report"], answer.get("themes", [])
        if not isinstance(report, str) or not report.strip() or not isinstance(themes, list):
            raise ValueError("invalid research report")
    except (TypeError, KeyError, ValueError) as exc:
        raise ModelError("模型返回的商品开发报告格式无效") from exc
    groups = {
        "卖点": "product",
        "款式规格": "product",
        "材质工艺": "product",
        "买家痛点": "review",
        "社媒使用场景": "post",
    }
    populations = {
        "product": {key for key in samples if "-评" not in key and "-帖" not in key},
        "review": {key for key in samples if "-评" in key},
        "post": {key for key in samples if "-帖" in key},
    }
    all_sample_keys = set(samples.keys())
    themes_by_key = defaultdict(set)
    theme_pool_size: dict[tuple[str, str], int] = {}
    for theme in themes:
        if not isinstance(theme, dict) or not isinstance(theme.get("refs"), list):
            continue
        group, label = theme.get("group"), theme.get("label")
        if not isinstance(group, str) or group not in groups or not isinstance(label, str) or not label.strip():
            continue
        clean_label = label.strip()[:100]
        target_pool = populations[groups[group]]
        # 若某类目（如商品详情）样本为 0，允许从已采集的全部样本中归类统计，避免主题被整组静默丢弃
        effective_pool = target_pool if target_pool else all_sample_keys
        if not effective_pool:
            continue
        matched = {
            cleaned
            for raw_ref in theme["refs"]
            if isinstance(raw_ref, str)
            and (cleaned := raw_ref.strip().strip("[]【】")) in effective_pool
        }
        if matched:
            themes_by_key[group, clean_label].update(matched)
            theme_pool_size[group, clean_label] = len(effective_pool)
    distribution = [
        {
            "group": group,
            "label": label,
            "count": len(refs),
            "sample": theme_pool_size[group, label],
            "share": round(float(ratio(len(refs), theme_pool_size[group, label]) or 0), 4),
            "refs": sorted(refs),
        }
        for (group, label), refs in sorted(themes_by_key.items(), key=lambda item: -len(item[1]))
        if refs
    ]
    return {"report": report, "distribution": distribution}

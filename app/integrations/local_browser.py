"""Read public product pages through the user's local Asklear connector."""
import asyncio
import json
import os
import re
import shutil
import threading
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

_SHARED_SESSION_ID: str | None = None
_SESSION_LOCK = threading.Lock()

LOGIN_MESSAGE = "该页面需要你在 Chrome 中完成登录或验证，完成后再点重跑"
_WALL = re.compile(
    r"请.{0,6}登录|登录后|登录才能|立即登录|登录验证|扫码|验证码|滑块验证|安全验证|人机验证|"
    r"账号登录|密码登录|登录页面|访问验证|请完成验证|captcha|login_required|needs_login.*?true|"
    r"https?://(?:login|passport)\.|sign in to continue", re.I,
)
_MARKETS = ("jd.com", "taobao.com", "tmall.com", "douyin.com", "jinritemai.com",
            "xiaohongshu.com", "xhslink.com", "yangkeduo.com", "pinduoduo.com", "1688.com")


def browser_status() -> dict:
    try:
        response = httpx.get("http://127.0.0.1:8765/health", trust_env=False, timeout=1.5)
        response.raise_for_status()
        data = response.json()
        if data.get("status", "ok") == "ok":
            return {"running": True, "extension_connected": data.get("extension_connected") is True}
    except Exception:
        pass
    return {"running": False, "extension_connected": False}


def _command():
    configured = os.getenv("ASKLEAR_BROWSER_AGENT_CMD", "").strip().strip('"')
    if configured:
        return configured
    candidate = (Path(__file__).resolve().parents[2].parent / "mcp_candidates" /
                 "asklear-browser-mcp/.venv/Scripts/asklear-browser-agent.exe")
    return str(candidate) if candidate.is_file() else shutil.which("asklear-browser-agent")


def _walk(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key, child
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            if isinstance(child, dict):
                yield None, child
            yield from _walk(child)


def _decode(result):
    parts = []
    if getattr(result, "structuredContent", None):
        parts.append(result.structuredContent)
    for block in result.content:
        text = getattr(block, "text", "")
        try:
            parts.append(json.loads(text))
        except ValueError:
            parts.append({"text": text})
    return parts


def _reviews(fields, text):
    samples = []

    def add(value):
        if isinstance(value, dict):
            value = next((value[k] for k in ("content", "reviewContent", "comment", "text", "body")
                          if isinstance(value.get(k), str)), "")
        if isinstance(value, str):
            value = value.strip()[:300]
            if len(value) >= 3 and value not in samples:
                samples.append(value)

    for key, value in fields:
        if key in ("reviews", "comments", "ratings", "评价", "买家评价") and isinstance(value, list):
            for row in value:
                add(row)
        elif key in ("review", "reviewContent", "commentContent"):
            add(value)
    section = False
    for line in text.splitlines():
        line = line.strip(" \t#*->|")
        match = re.match(r"(?:买家|用户|顾客|消费者|商品)?(?:评价|评论|追评|好评|差评)\s*[:：]\s*(.+)", line)
        if match:
            add(match[1])
        elif re.match(r"^(?:商品评价|宝贝评价|买家评价|用户评价|全部评价|商品评论|评价|评论)(?:$|[\s（(0-9])", line):
            section = True
        elif re.match(r"商品详情|猜你喜欢|相关推荐|问大家|查看全部|店铺推荐|商品规格", line):
            section = False
        elif section and re.match(r"(?:.{1,16}\*{2,}.{0,8}[:：]|[“「]|(?:\d+[.、]\s*))", line):
            add(line)
        elif section and len(line) >= 6 and re.search(r"[，。！？]", line) and "http" not in line:
            add(line)
    return samples[:5]


def _parse(parts, url, reviews):
    fields = list(_walk(parts))
    text = "\n".join(v for k, v in fields if isinstance(v, str) and k in (
        "text", "markdown", "content", "innerText", "page_text", "excerpt", "result", "body",
    ))[:120000].replace("**", "")
    if reviews:
        samples = _reviews(fields, text)
        return {"ok": bool(samples), "reviews": samples, "message": "" if samples else "未找到买家评价"}

    def pick(keys, pattern):
        for k, v in fields:
            if k in keys and type(v) in (str, int, float) and str(v).strip():
                return str(v).strip()
        match = re.search(pattern, text, re.I)
        return match[1].strip() if match else ""

    price = pick(("price", "sale_price", "salePrice", "价格"),
                 r"(?:到手价|券后价|售价|价格|现价|[¥￥])[\s:：¥￥]*([\d,.]+)")
    number = re.search(r"\d{1,10}(?:\.\d+)?", price.replace(",", ""))
    image = pick(("image_url", "imageUrl", "main_image", "mainImage", "picUrl", "image", "主图"),
                 r"(?:!\[[^\]]*\]\(|主图\s*[:：]\s*)([^\s)]+)")
    if image:
        image = urljoin(url, image)
        if urlsplit(image).scheme not in ("https", "http"):
            image = ""
    shop = pick(("shop_name", "shopName", "shop", "店铺"),
                r"(?:店铺(?:名称)?|商家)\s*[:：]\s*([^\n|]{1,60})")
    link = re.search(r"\[([^\]\n]{1,60}?)\]\((?:https?:)?//shop[^)]+\)", text, re.I)
    if link and (not shop or shop.startswith("[")):
        shop = link[1]
    shop = re.sub(r"\s*[0-5]\.\d+.*$", "", shop).strip()
    data = {
        "price": float(number[0]) if number else None,
        "image_url": image or None,
        "shop_name": shop[:60],
        "sales_text": pick(("sales_text", "sales", "销量"), r"((?:已售|月销|销量)[：:\s]*[\d.+万千,]+[件人+]?)")[:60],
        "promo": pick(("promo", "promotion", "促销"),
                      r"(?:促销[:： ]*|优惠[:： ]*|(?=(?:领取)?政府补贴|满\s*\d+(?:\.\d+)?\s*减|立减\s*[¥￥]?\s*\d))"
                      r"([^\n|\]]{1,100})")[:100],
    }
    if not any(v is not None and v != "" for v in data.values()):
        return {"ok": False, "message": "页面未返回商品详情"}
    return {"ok": True, **data, "excerpt": text[:500]}


def _review_button(parts):
    fields = list(_walk(parts))
    snapshot = next((v for k, v in fields if k == "snapshot_id" and isinstance(v, str) and v), None)
    for _, item in fields:
        if not isinstance(item, dict) or item.get("clickable") is False:
            continue
        ref = item.get("element_ref") or item.get("ref")
        sid = item.get("snapshot_id") or snapshot
        if not (isinstance(ref, str) and ref and isinstance(sid, str) and sid):
            continue
        if any("评价" in str(item.get(k, "")) for k in ("text", "label", "name", "aria_label", "innerText")):
            return {"snapshot_id": sid, "element_ref": ref}
    return None


async def _read_page(session, url, reviews):
    global _SHARED_SESSION_ID
    args = {"url": url, "visibility": "silent"}
    if _SHARED_SESSION_ID:
        args["session_id"] = _SHARED_SESSION_ID
    for attempt in range(2):
        result = await session.call_tool("navigate", args)
        parts = _decode(result)
        failure = next((v for k, v in _walk(parts) if k in ("code", "error", "text")
                        and v in ("session_mismatch", "browser_capacity")), None)
        if not failure:
            break
        _SHARED_SESSION_ID = None
        if attempt:
            message = "本机浏览器会话已满" if failure == "browser_capacity" else "本机浏览器会话已失效"
            return {"ok": False, "message": message}
        args = {"url": url, "visibility": "silent"}

    if not result.isError:
        # 即使跳转到登录页，也要保留本次已分配的标签页。
        _SHARED_SESSION_ID = next((v for k, v in _walk(parts)
                                   if k == "session_id" and isinstance(v, str) and v), args.get("session_id"))
    session_id = _SHARED_SESSION_ID
    tool = "navigate"
    while True:
        if _WALL.search(json.dumps(parts, ensure_ascii=False)):
            return {"ok": False, "needs_login": True, "message": LOGIN_MESSAGE}
        if result.isError and tool not in ("observe", "click"):
            return {"ok": False, "message": "本机浏览器未能读取该页面"}
        if not session_id:
            return {"ok": False, "message": "未取得浏览器会话"}
        if tool == "extract":
            return _parse(parts, url, reviews)

        args = {"session_id": session_id}
        if reviews and tool == "navigate":
            tool = "observe"
        elif tool in ("observe", "click"):
            button = _review_button(parts) if tool == "observe" and not result.isError else None
            if button:
                tool = "click"
                args.update(button)
            else:
                tool = "scroll"
                args["pixels"] = 1600
        else:
            tool = "extract"
        result = await session.call_tool(tool, args)
        parts = _decode(result)


async def _collect(command, url, reviews):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=command, args=[], env={"PYTHONIOENCODING": "utf-8"})
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        return await _read_page(session, url, reviews)


async def _fetch(url, reviews):
    try:
        # Links can originate in client-supplied context. Keep local and unrelated hosts out.
        parts = urlsplit(url)
        host = parts.hostname or ""
        if (parts.scheme not in ("http", "https") or parts.username is not None or "\\" in url
                or parts.port not in (None, 80, 443)
                or not any(host == domain or host.endswith("." + domain) for domain in _MARKETS)):
            return {"ok": False, "message": "请提供支持的电商平台商品链接"}
        command = _command()
        if not command:
            return {"ok": False, "message": "未找到本机浏览器采集程序"}

        # A dedicated loop also supports subprocess pipes on Windows selector-based servers.
        def run():
            # 每次采集在独立事件循环中运行，跨线程锁要覆盖导航到提取的全过程。
            if not _SESSION_LOCK.acquire(timeout=25):
                raise asyncio.TimeoutError
            try:
                return asyncio.run(asyncio.wait_for(_collect(command, url, reviews), timeout=22))
            finally:
                _SESSION_LOCK.release()

        return await asyncio.to_thread(run)
    except asyncio.TimeoutError:
        return {"ok": False, "message": "本机浏览器读取超时"}
    except Exception:
        return {"ok": False, "message": "本机浏览器读取失败，请稍后重试"}


async def fetch_product_page(url: str) -> dict:
    return await _fetch(url, False)


async def fetch_product_reviews(url: str) -> dict:
    return await _fetch(url, True)

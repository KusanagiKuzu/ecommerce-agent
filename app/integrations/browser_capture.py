"""One persistent Chrome tab. Only the worker thread touches Playwright objects."""

import asyncio
import base64
import hashlib
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from concurrent.futures import Future
from importlib.util import find_spec
from pathlib import Path
from queue import Empty, Queue
from shutil import which
from urllib.parse import urlsplit

from app.integrations.local_browser import _MARKETS, _WALL

_ROOT = Path(__file__).resolve().parents[2]
PROFILE_DIR = Path(os.getenv("AURA_BROWSER_PROFILE_DIR") or _ROOT / ".browser_profile")
CAPTURE_DIR = Path(os.getenv("AURA_CAPTURE_DIR") or _ROOT / "data" / "workbench_captures")
LOGIN_MESSAGE = "该页面需要你在采集浏览器中完成登录，完成后再点重跑"
VERIFICATION_MESSAGE = "该商品在后台浏览器触发了临时安全验证（你的登录态仍在），已尝试备用通道或请稍后重跑"
_PROBE = object()
_jobs = Queue()
_lock = threading.Lock()
_running = threading.Event()
_worker = None


_PLATFORMS = (
    ("taobao", "淘宝 / 天猫", "https://www.taobao.com", ("taobao.com", "tmall.com"),
     {"cookie2", "unb", "sgcookie"}),
    ("jd", "京东", "https://www.jd.com", ("jd.com",), {"pt_key", "thor"}),
    ("douyin", "抖音电商", "https://www.douyin.com", ("douyin.com", "jinritemai.com"),
     {"sessionid", "sessionid_ss"}),
    ("xiaohongshu", "小红书", "https://www.xiaohongshu.com", ("xiaohongshu.com",), {"web_session"}),
    ("pinduoduo", "拼多多", "https://mobile.yangkeduo.com", ("yangkeduo.com", "pinduoduo.com"),
     {"PDDAccessToken"}),
)


def _login_rows(metadata=()):
    active = set()
    for host, name in metadata:
        host = host.lower().lstrip(".")
        for platform, _, _, domains, names in _PLATFORMS:
            if name in names and any(host == d or host.endswith("." + d) for d in domains):
                active.add(platform)
    return [{"platform": key, "label": label, "logged_in": key in active, "login_url": url}
            for key, label, url, _, _ in _PLATFORMS]


def _context_logins(context):
    now = time.time()
    return _login_rows((c["domain"], c["name"]) for c in context.cookies()
                       if c.get("expires", -1) == -1 or c["expires"] > now)


def platform_login_status() -> list[dict]:
    if _running.is_set():
        future = Future()
        _jobs.put((future, None, None))
        try:
            return future.result(timeout=2)
        except TimeoutError:
            future.cancel()
            return _login_rows()

    path = PROFILE_DIR / "Default" / "Network" / "Cookies"
    try:
        if path.is_file():
            # Chromium timestamps count microseconds since 1601. Zero denotes a session.
            now = int((time.time() + 11644473600) * 1_000_000)
            with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
                return _login_rows(db.execute(
                    "SELECT host_key, name FROM cookies WHERE expires_utc = 0 OR expires_utc > ?", (now,)
                ))
    except (OSError, sqlite3.Error, ValueError):
        pass
    return _login_rows()


def _chrome():
    for root in (os.getenv("PROGRAMFILES", r"C:\Program Files"), os.getenv("PROGRAMFILES(X86)"),
                 os.getenv("LOCALAPPDATA")):
        if root:
            path = Path(root) / "Google/Chrome/Application/chrome.exe"
            if path.is_file():
                return str(path)
    return which("google-chrome") or which("chrome")


def capture_browser_status() -> dict:
    return {"playwright_available": find_spec("playwright") is not None,
            "chrome_found": bool(_chrome()), "browser_running": _running.is_set(),
            "profile_initialized": (PROFILE_DIR / "Default").is_dir()}


def _allowed(url):
    if not isinstance(url, str) or re.search(r"[\\\x00-\x20\x7f]", url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        return (parts.scheme in ("https", "http") and parts.username is None
                and parts.port in (None, 80, 443) and re.fullmatch(r"[a-z0-9.-]+", host)
                and any(host == d or host.endswith("." + d) for d in _MARKETS))
    except ValueError:
        return False


def read_capture_file(filename: str) -> Path | None:
    if not re.fullmatch(r"cap_[a-f0-9]{12}\.jpg", filename):
        return None
    path = CAPTURE_DIR / filename
    return path if path.is_file() and not path.is_symlink() else None


def _launch(driver, *, headless):
    options = dict(user_data_dir=str(PROFILE_DIR), headless=headless, viewport={"width": 1280, "height": 800},
                   locale="zh-CN",
                   user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                              "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
                   timeout=6000)
    try:
        context = driver.chromium.launch_persistent_context(channel="chrome", **options)
    except Exception:
        path = _chrome()
        if not path:
            raise
        context = driver.chromium.launch_persistent_context(executable_path=path, **options)
    try:
        page = context.pages[0] if context.pages else context.new_page()
        for extra in context.pages[1:]:
            extra.close()
        context.on("page", lambda extra: extra.close() if extra != page else None)
        page.on("close", lambda _: _running.clear())
        context.on("close", lambda _: _running.clear())
        _running.set()
        return context, page
    except Exception:
        context.close()
        raise


def _serve():
    driver = context = page = None
    headless = True
    while True:
        try:
            future, url, reviews = _jobs.get(timeout=0.4 if page else None)
        except Empty:
            # Pump close and popup events even while waiting for the next product.
            try:
                page.wait_for_timeout(10)
            except Exception:
                _running.clear()
                page = None
            continue
        if not future.set_running_or_notify_cancel():
            continue
        if url is None:
            try:
                result = _context_logins(context) if context and _running.is_set() else _login_rows()
            except Exception:
                result = _login_rows()
            future.set_result(result)
            continue
        try:
            if driver is None:
                from playwright.sync_api import sync_playwright
                driver = sync_playwright().start()
            if not page or not _running.is_set() or page.is_closed() or (reviews is None and headless):
                if context:
                    try:
                        context.close()
                    except Exception:
                        pass
                headless = reviews is not None
                context, page = _launch(driver, headless=headless)
            page.goto(url, wait_until="domcontentloaded", timeout=16000)
            if reviews is None:
                page.bring_to_front()
                result = {"ok": True}
            else:
                result = _capture(page, url, reviews)
        except Exception:
            result = {"ok": False, "message": "采集浏览器无法打开页面，请检查浏览器和商品链接"}
        future.set_result(result)


def _submit(url, reviews):
    global _worker
    future = Future()
    if not _allowed(url):
        future.set_result({"ok": False, "message": "仅支持指定电商平台的链接"})
        return future
    with _lock:
        if not _worker or not _worker.is_alive():
            _worker = threading.Thread(target=_serve, name="workbench-chrome", daemon=True)
            _worker.start()
        _jobs.put((future, url, reviews))
    return future


def open_login_browser(url: str = "https://www.taobao.com") -> dict:
    future = _submit(url, None)
    try:
        return future.result(timeout=25)
    except TimeoutError:
        future.cancel()
        return {"ok": False, "message": "打开采集浏览器超时，请稍后重试"}


async def capture_product_page(url: str, *, include_reviews: bool = True, probe_only: bool = False) -> dict:
    try:
        return await asyncio.wait_for(asyncio.wrap_future(_submit(url, _PROBE if probe_only else include_reviews)), 25)
    except asyncio.TimeoutError:
        return {"ok": False, "message": "采集超时，请稍后重试"}


_PRODUCT = r"""() => {
    const text = document.body.innerText;
    const lines = text.split(/\n+/).map(s => s.trim());
    const first = selector => Array.from(document.querySelectorAll(selector))
        .map(el => el.innerText?.trim()).find(Boolean) || '';
    const price = first('[class*="price" i]:not([class*="original" i]), #jd-price')
        .replace(/,/g, '').match(/\d+(?:\.\d+)?/) || text.replace(/,/g, '').match(/[¥￥]\s*(\d+(?:\.\d+)?)/);
    let area = 0, image_url = null;
    for (const img of document.images) {
        const src = img.currentSrc || img.src;
        const r = img.getBoundingClientRect();
        if (!/^https?:\/\//i.test(src) || /avatar|icon|logo|头像/i.test([src,img.alt,img.className].join(' '))
            || img.naturalWidth < 120 || img.naturalHeight < 120 || !img.checkVisibility({opacityProperty:true,visibilityProperty:true})) continue;
        const width = Math.min(innerWidth,r.right) - Math.max(0,r.left);
        const height = Math.min(innerHeight,r.bottom) - Math.max(0,r.top);
        if (width >= 120 && height >= 120 && width*height > area) {
            area = width*height;
            image_url = src;
        }
    }
    const shop = first('[class*="shopName" i],[class*="shop-name" i],[class*="seller-name" i],.shopname a')
        || lines.find(s => /旗舰店$|专营店$|专卖店$/.test(s) && s.length <= 60);
    return {price: price ? Number(price[1] || price[0]) : null,
        shop_name: shop?.slice(0,80) || null, image_url,
        sales_text: text.match(/(?:已售出?|月销(?:量)?)\s*[:：]?\s*[\d.,]+[万亿千+件笔人]*/)?.[0] || null,
        promo: lines.filter(s => /补贴|满\s*\d+.*减|券/.test(s) && s.length <= 80).slice(0,3).join('、') || null};
}"""

_REVIEWS = r"""() => {
    const snippets = new Set();
    const roots = '[class*="comment" i],[class*="review" i]:not([class*="preview" i]),[class*="rate" i],[data-review-id],#comment';
    const text = '[class*="content" i],[class*="text" i],[class*="detail" i]';
    const candidates = [...document.querySelectorAll('[itemprop="reviewBody"],.tm-rate-fulltxt,.tb-tbcr-content,.comment-con,.commentInfo')];
    for (const root of document.querySelectorAll(roots)) {
        if (root.matches(text) || root.matches('[data-review-id],.comment-item,.review-item,.rate-item')) candidates.push(root);
        else candidates.push(...root.querySelectorAll(text));
    }
    for (const body of new Set(candidates)) {
        if (body.closest('nav,button,a,[role="tab"],[role="button"],[class*="filter" i],[class*="toolbar" i]')
            || body.querySelector('button,[role="tab"],' + text) || !body.getClientRects().length) continue;
        const value = body.innerText?.trim();
        if (!value || value.length < 2 || value.length > 600 || !/[\p{L}]/u.test(value)
            || /全部评价|用户评价|商品评价|宝贝评价|暂无评价|系统默认|未填写评价|好评率|查看更多|商家回复|^评价|^(全部|好评|中评|差评|有图|追评|点赞|回复|展开|收起|筛选|排序|上一页|下一页)[\s\d万+()（）]*$/.test(value)) continue;
        snippets.add(value.slice(0,200));
        if (snippets.size === 5) break;
    }
    return [...snippets];
}"""


_LOGIN_URL = re.compile(r"login\.|passport\.", re.I)
_VERIFICATION_URL = re.compile(r"punish|baxia|verify|sec\.taobao|captcha", re.I)


RESTRICTED_MESSAGE = "该页面被平台限制展示，已跳过截图与识图"


def _blocked(page, has_price=False):
    if _VERIFICATION_URL.search(page.url):
        return {"ok": False, "needs_login": True, "message": VERIFICATION_MESSAGE}
    if _LOGIN_URL.search(page.url):
        return {"ok": False, "needs_login": True, "message": LOGIN_MESSAGE}
    text = page.evaluate("() => document.body?.innerText || ''").strip()
    if re.search(r"滑块|安全验证|人机验证|滑动验证|访问验证|请完成验证|captcha", text, re.I):
        return {"ok": False, "needs_login": True, "message": VERIFICATION_MESSAGE}
    if not has_price and (_WALL.search(text) or "登录查看更多" in text):
        return {"ok": False, "needs_login": True, "message": LOGIN_MESSAGE}
    if (re.search(r"暂时无法展示该商品的信息|页面不存在|商品不存在|商品已下架", text)
            or (not has_price and (not text or re.search(r"打开\s*抖音\s*APP", text, re.I)))):
        return {"ok": False, "message": RESTRICTED_MESSAGE}
    if not _allowed(page.url):
        return {"ok": False, "message": "页面已离开支持的电商平台"}
    return None


def _capture(page, url, include_reviews):
    page.wait_for_timeout(1500)
    if _LOGIN_URL.search(page.url) or _VERIFICATION_URL.search(page.url) or not _allowed(page.url):
        return _blocked(page)
    fields = page.evaluate(_PRODUCT)
    has_price = (fields.get("price") or 0) > 0
    if error := _blocked(page, has_price):
        return error
    if include_reviews is _PROBE:
        return {"ok": bool(has_price or fields.get("shop_name") or fields.get("sales_text"))}
    jpeg = page.screenshot(type="jpeg", quality=82, full_page=False, timeout=3000)
    if error := _blocked(page, has_price):
        return error
    reviews = []
    review_image = None
    if include_reviews:
        for _ in range(2):
            page.mouse.wheel(0, 600)
            page.wait_for_timeout(600)
            if error := _blocked(page, has_price):
                return error
        count = r"\s*[·•]?\s*[（(]?[\d.,万亿千+条人\s]*[）)]?\s*[>›»]?$"
        for title in (r"查看\s*全部评价", r"用户评价", r"宝贝评价",
                      r"(?:查看|更多)?\s*(?:宝贝评价|用户评价|商品评价|全部评价|累计评价|评价)"):
            try:
                tab = page.get_by_text(re.compile("^" + title + count)).filter(visible=True)
                if not tab.count():
                    continue
                tab.first.click(timeout=1500)
                page.wait_for_timeout(1200)
                break
            except Exception:
                if error := _blocked(page, has_price):
                    return error
        if error := _blocked(page, has_price):
            return error
        try:
            reviews = page.evaluate(_REVIEWS)
        except Exception:
            pass
        if error := _blocked(page, has_price):
            return error
        try:
            viewport = page.screenshot(type="jpeg", quality=82, full_page=False, timeout=3000)
            review_image = "data:image/jpeg;base64," + base64.b64encode(viewport).decode("ascii")
        except Exception:
            pass  # Keep DOM reviews if the viewport could not be captured.
        if error := _blocked(page, has_price):
            return error
    filename = f"cap_{hashlib.sha1(url.encode()).hexdigest()[:12]}.jpg"
    CAPTURE_DIR.mkdir(parents=True, exist_ok=True)
    temporary = CAPTURE_DIR / (filename + ".tmp")
    temporary.write_bytes(jpeg)
    temporary.replace(CAPTURE_DIR / filename)
    return {"ok": True, **fields, "reviews": reviews, "screenshot_file": filename,
            "review_screenshot_data_url": review_image,
            "screenshot_url": "/api/workbench/captures/" + filename,
            "screenshot_data_url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")}

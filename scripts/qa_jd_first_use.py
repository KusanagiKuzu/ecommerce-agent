"""Chrome 内部回归，不计入首次使用者样本。"""
import os
import secrets
import sys

from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from qa_stage0 import database, serve, sync_playwright
from jd_first_use import ORIGIN, application, close_days, local_only


def enter(browser, base, password, width):
    page = browser.new_page(viewport={"width": width, "height": 844})
    page.set_default_timeout(15000)
    page.goto(base + "/assistant")
    page.get_by_placeholder("请输入用户名").fill("admin")
    page.get_by_placeholder("请输入密码").fill(password)
    page.locator("button[type=submit]").click()
    page.locator(".markdown-body").filter(has_text="已建立掉单调查").first.wait_for()
    fit(page)
    return page


def fit(page):
    if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
        raise RuntimeError("页面横向溢出")


def send(page, expected, message=None, *, permission=None):
    box = page.locator("textarea[aria-label]").first
    if message:
        box.fill(message)
    elif not box.input_value():
        raise RuntimeError("未带入审批草稿")
    page.locator('button[aria-label="发送"]').click()
    if permission:
        page.get_by_role("button", name=permission, exact=True).click()
    answer = page.locator(".markdown-body").last.filter(has_text=expected)
    if expected != "未自动重试":
        answer = answer.filter(has_text="记录时间（北京时间）")
    answer.wait_for(timeout=25000)
    page.locator('button[aria-label="发送"]').wait_for()
    fit(page)


def run(browser, password, home):
    from sqlalchemy import select, func
    app = application()
    from app.db.models import ConversationMessage, Investigation, StoreDaily
    from app.services.order_investigations import trial_tasks
    sessions = app.state.sessions
    from jd_limited_ai import LimitedRouter
    app.state.chat.jd_router = LimitedRouter(home, 1, "offline")
    app.state.jd_limited_ai = True
    close_days(sessions, 0, fresh=True)
    with serve(app) as base:
        page = enter(browser, base, password, 390)
        page.get_by_role("note").filter(has_text="按用量计费").wait_for()
        with patch("jd_limited_ai.request", side_effect=[
            {"is_available": True, "balance_infos": [{"currency": "CNY", "total_balance": "2"}]},
            {"id": "offline", "usage": {"prompt_tokens": 120, "completion_tokens": 8,
             "prompt_cache_hit_tokens": 0, "total_tokens": 128},
             "choices": [{"message": {"content": '{"topic":"diagnosis"}'}}]},
        ]) as transport:
            send(page, "-176.0", "顾客到了店里却没买是怎么回事？")
            send(page, "未自动重试", "附近商家在做什么？")
            assert [call.args[0] for call in transport.call_args_list] == ["GET", "POST"]
        send(page, "全店订单变化", "最近店里生意怎么样了？")
        send(page, "74.00 → 74.00", "这款售价有变动吗？")
        send(page, "未获财务读取授权", "能看这款的净利润吗？", permission="仅拒绝这一次")
        send(page, "近期净利润", "算一下这款的收益和净利率", permission="仅允许这一次")
        send(page, "自家商品，还是京东候选", "三款销量和单价怎么比？")
        send(page, "店里卖的杯子", "没看懂")
        send(page, "-176.0", "怎么少了这么多单？")
        send(page, "模拟对照", "同行那边呢？")
        body = page.locator(".markdown-body").last.inner_text()
        assert "供应商采集失败" in body and "不可比" in body
        send(page, "维持原价", "那接下来怎么办？")
        send(page, "已关联模拟竞品", "我确认关联模拟竞品 A。")
        send(page, "让利上限", "给我一份模拟调价方案")
        send(page, "尚未执行", "好")
        page.get_by_role("link", name="查看方案、审批与复盘").click()
        panel = page.get_by_role("region", name="京东模拟店经营调查")
        panel.get_by_text("本次调查未调整模拟广告预算。").wait_for()
        fit(page)
        panel.get_by_role("link", name="批准 72 元草稿").click()
        page.locator(".markdown-body").first.wait_for()
        assert close_days(sessions, 4) == ORIGIN
        send(page, "尚未执行")
        with sessions() as db:
            task, = trial_tasks(db, "admin")
            assert task["versions"][0]["status"] == "已批准"
        page.context.close()
        print("PASS mobile discovery, dialogue, draft, pause and approval", flush=True)

    app = application()
    sessions = app.state.sessions
    def counts():
        with sessions() as db:
            return tuple(db.scalar(select(func.count()).select_from(t))
                         for t in (Investigation, StoreDaily, ConversationMessage))
    close_days(sessions, 4)
    before = counts()
    close_days(sessions, 4)
    assert counts() == before and before[0] == 1
    with serve(app) as base:
        for width in (1440, 1024, 390):
            page = enter(browser, base, password, width)
            page.locator(".markdown-body").filter(has_text="恢复").filter(has_text="74").last.wait_for()
            send(page, "未调整模拟广告预算", "广告预算改了吗？")
            page.get_by_role("link", name="查看方案、审批与复盘").click()
            page.locator("summary").filter(has_text="已到期").first.click()
            fit(page)
            page.context.close()
            print("PASS restored report and task history", width, flush=True)


if __name__ == "__main__":
    with database() as url, sync_playwright() as pw:
        password = secrets.token_hex(24)
        os.environ.update(DATABASE_URL=url, ADMIN_DEFAULT_PASSWORD=password, JWT_SECRET=secrets.token_hex(32))
        sys.addaudithook(local_only)
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            with TemporaryDirectory() as root:
                run(browser, password, Path(root) / "sample")
        finally:
            browser.close()

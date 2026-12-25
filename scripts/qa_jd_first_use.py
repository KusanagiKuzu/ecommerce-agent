"""Chrome 内部回归，不计入首次使用者样本。"""
import os
import secrets
import sys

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


def send(page, expected, message=None):
    box = page.locator("textarea[aria-label]").first
    if message:
        box.fill(message)
    elif not box.input_value():
        raise RuntimeError("未带入审批草稿")
    page.locator('button[aria-label="发送"]').click()
    page.locator(".markdown-body").last.filter(has_text=expected).filter(
        has_text="记录时间（北京时间）").wait_for(timeout=25000)
    fit(page)


def run(browser, password):
    from sqlalchemy import select, func
    app = application()
    from app.db.models import ConversationMessage, Investigation, StoreDaily
    from app.services.order_investigations import trial_tasks
    sessions = app.state.sessions
    close_days(sessions, 0, fresh=True)
    with serve(app) as base:
        page = enter(browser, base, password, 390)
        send(page, "-176.0", "怎么少了这么多单？")
        send(page, "模拟对照", "同行那边呢？")
        body = page.locator(".markdown-body").last.inner_text()
        assert "供应商采集失败" in body and "不可比" in body
        send(page, "维持原价", "那接下来怎么办？")
        send(page, "已关联模拟竞品", "用模拟竞品A做对照")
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
            run(browser, password)
        finally:
            browser.close()

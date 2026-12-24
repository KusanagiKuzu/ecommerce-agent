"""仅在一次性本机 PostgreSQL 副本通过 Chrome 演练模拟批准，绝不接管常驻站。"""
import os
import secrets
from datetime import date, timedelta

from sqlalchemy import select

from qa_stage0 import database, serve, sync_playwright
from qa_jd_orders import open_report


def run(url, browser):
    password = secrets.token_hex(16)
    os.environ.update(DATABASE_URL=url, ADMIN_USERNAME="admin", ADMIN_DEFAULT_PASSWORD=password,
                      JWT_SECRET=secrets.token_hex(32), SCHEDULER_ENABLED="0", REDIS_URL=" ",
                      RAG_EMBEDDING_MODEL=" ", HF_HUB_OFFLINE="1", INVESTIGATIONS_ENABLED="1",
                      AD_REPORTS_ENABLED="1", LLM_PROVIDER="missing", DEEPSEEK_API_KEY=" ")
    from app.main import app, create_app
    from app.db.models import StoreDaily, StoreMembership, User
    from app.services.daily_analysis import run_daily_analysis
    from app.services.order_investigations import open_alerts
    from app.services.simulated_store import advance, CATALOG, metadata, STORE
    from app.services.simulated_prices import read
    sessions = app.state.sessions
    sessions.configure(info={"jd_simulation": True})
    metadata.create_all(sessions.kw["bind"])
    origin = date(2026, 12, 22)

    def close_day(offset):
        day = origin + timedelta(days=offset)
        end = advance(sessions, day, mode="accelerated", origin=origin)
        if end != day:
            return end
        with sessions.begin() as db:
            if not offset:
                db.add(StoreMembership(user_id=db.scalar(select(User.id).filter_by(username="admin")),
                                       store=STORE, platform="jd"))
            run_daily_analysis(db, day)
        open_alerts(sessions, day)
        return end

    close_day(0)
    with serve(app) as base:
        page = open_report(browser, base, password, 1366)

        def send(question, expected):
            box = page.locator("textarea[aria-label]").first
            box.fill(question)
            page.locator('button[aria-label="发送"]').click()
            page.locator(".markdown-body").last.filter(has_text=expected).wait_for()
            page.locator('button[aria-label="发送"]').wait_for()
            print("PASS", question, expected, flush=True)

        send("原因不明，继续查", "-176.0")
        send("分析竞品", "不可比")
        send("确认关联模拟竞品 A #1", "已关联模拟竞品")
        send("提出调价方案", "让利上限")
        if close_day(1) != origin:
            raise RuntimeError("待批准仍推进了日期")
        send("批准模拟调价 #1 v1", "尚未执行")
        page.context.close()

    restored = create_app()
    sessions = restored.state.sessions
    sessions.configure(info={"jd_simulation": True})
    for offset in range(1, 5):
        day = close_day(offset)
        with sessions() as db:
            row = db.scalar(select(StoreDaily).filter_by(day=day, sku=CATALOG[3]))
            if not row or row.sales != row.units * (72 if offset <= 3 else 74):
                raise RuntimeError("生效或恢复日期错误")
            print(day, read(db, 1)["receipt"], flush=True)
    with serve(restored) as base:
        page = open_report(browser, base, password, 390)
        page.locator(".markdown-body").filter(has_text="观察到期").last.wait_for()
        send("查看调价复盘", "已核实 2026-12-26 恢复 74 元")
        page.context.close()


if __name__ == "__main__":
    with database() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            run(url, browser)
        finally:
            browser.close()

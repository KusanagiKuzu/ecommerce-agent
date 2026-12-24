"""仅在一次性本机 PostgreSQL 副本通过 Chrome 演练模拟批准，绝不接管常驻站。"""
import argparse
import asyncio
from threading import Event
import os
import secrets
from datetime import date, timedelta

from sqlalchemy import func, select

from qa_stage0 import database, serve, sync_playwright
from qa_jd_orders import open_report


def run(url, browser, market):
    password = secrets.token_hex(16)
    os.environ.update(DATABASE_URL=url, ADMIN_USERNAME="admin", ADMIN_DEFAULT_PASSWORD=password,
                      JWT_SECRET=secrets.token_hex(32), SCHEDULER_ENABLED="0", REDIS_URL=" ",
                      RAG_EMBEDDING_MODEL=" ", HF_HUB_OFFLINE="1", INVESTIGATIONS_ENABLED="1",
                      AD_REPORTS_ENABLED="1", LLM_PROVIDER="missing", DEEPSEEK_API_KEY=" ")
    from app.main import app, create_app
    from app.db.models import ConversationMessage, ConversationSession, StoreDaily, StoreMembership, User
    from app.services.daily_analysis import run_daily_analysis
    from app.services.order_investigations import open_alerts
    from app.services.simulated_store import advance, CATALOG, metadata, STORE
    from app.services.simulated_prices import read
    sessions = app.state.sessions
    sessions.configure(info={"jd_simulation": True})
    metadata.create_all(sessions.kw["bind"])
    origin = date(2026, 12, 24 if market else 22)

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

    from jd_site import load_candidates
    from app.services.jd_market import candidates
    if market and load_candidates(sessions) != 3:
        raise RuntimeError("缺少本机京东历史回执")
    with sessions() as db:
        pid = db.scalar(select(candidates.c.product_id).order_by(candidates.c.product_id))
    close_day(0)
    with serve(app) as base:
        page = open_report(browser, base, password, 1366)

        def send(question, expected, *, wait_history=True):
            with sessions() as db:
                cid = db.scalars(select(ConversationSession.id).filter_by(title="模拟店经营汇报")).one()
                stmt = select(func.max(ConversationMessage.id)).filter_by(conversation_id=cid, role="assistant")
                before = db.scalar(stmt)
            box = page.locator("textarea[aria-label]").first
            box.fill(question)
            page.locator('button[aria-label="发送"]').click()
            for _ in range(150):
                with sessions() as db:
                    latest = db.scalar(stmt)
                    if latest and latest > before:
                        answer = db.get(ConversationMessage, latest).content
                        if expected not in answer:
                            raise RuntimeError(f"新回答未含 {expected}")
                        break
                page.wait_for_timeout(100)
            else:
                raise RuntimeError(f"未保存包含 {expected} 的新回复")
            page.locator('button[aria-label="发送"]').wait_for()
            if not wait_history:
                return
            last = page.locator(".markdown-body").last
            last.filter(has_text=expected).filter(has_text="记录时间（北京时间）").wait_for(timeout=20000)
            print("PASS", question.replace(pid, "[商品]") if market else question, expected, flush=True)

        send("原因不明，继续查", "-176.0")
        send("分析竞品", "不可比")
        if market:
            send("查看京东候选", "结果截断")
            body = page.locator(".markdown-body").last.inner_text()
            if not all(k in body for k in ("报价变更，未启动", "供应商采集失败", "当次未取得价格和促销")):
                raise RuntimeError("缺少本次京东详情失败回执")
            send(f"确认关注并关联京东商品 {pid} #1", "未发起采集或调价")
        send("确认关联模拟竞品 A #1", "已关联模拟竞品")
        send("提出调价方案", "让利上限")
        if close_day(1) != origin:
            raise RuntimeError("待批准仍推进了日期")
        if market:
            send("修订模拟调价 #1 v1 为73元", "74 → 73")
            send("批准模拟调价 #1 v1", "不匹配")
            if close_day(1) != origin:
                raise RuntimeError("旧版本错误解除暂停")
            send("批准模拟调价 #1 v2", "尚未执行")
        else:
            send("批准模拟调价 #1 v1", "尚未执行")
        page.context.close()

    restored = create_app()
    sessions = restored.state.sessions
    sessions.configure(info={"jd_simulation": True})
    for offset in range(1, 5):
        day = close_day(offset)
        with sessions() as db:
            row = db.scalar(select(StoreDaily).filter_by(day=day, sku=CATALOG[3]))
            if not row or row.sales != row.units * ((73 if market else 72) if offset <= 3 else 74):
                raise RuntimeError("生效或恢复日期错误")
            print(day, read(db, 1)["receipt"], flush=True)
    hold, delayed, released = Event(), Event(), Event()

    @restored.middleware("http")
    async def delay_one_history(request, call_next):
        response = await call_next(request)
        if hold.is_set() and request.url.path == "/chat/history":
            hold.clear()
            delayed.set()
            await asyncio.sleep(3)
            released.set()
        return response

    with serve(restored) as base:
        page = open_report(browser, base, password, 390)
        page.locator(".markdown-body").filter(has_text="观察到期").last.wait_for()
        send("查看调价复盘", f"已核实 {origin + timedelta(days=4)} 恢复 74 元")
        send("查看调价记录", "让利上限")
        history = page.locator(".markdown-body").last.inner_text()
        if not all(k in history for k in ("继续观察", "已批准", "恢复 74 元")):
            raise RuntimeError("调价恢复后历史回执不完整")
        if market:
            send("对比调价版本", "v2 · 73 元 · 已到期")
            send("查看调价复盘 #1 v1", "已替代")
            hold.set()
            send("查看已关联竞品", "解除请回复", wait_history=False)
            if not delayed.wait(5):
                raise RuntimeError("未拦截上一轮历史")
            send("查看竞品复盘", "暂无详情快照", wait_history=False)
            if released.is_set():
                raise RuntimeError("未覆盖并发回读窗口")
            released.wait(5)
            page.wait_for_timeout(500)
            page.locator(".markdown-body").last.filter(has_text="暂无详情快照").filter(
                has_text="记录时间（北京时间）").wait_for(timeout=5000)
            print("PASS delayed history did not overwrite newer turn")
            # 故障注入仅在一次性数据库，不触发供应商或操作常驻关注。
            from app.db.models import Watch, ManualCollection
            with sessions.begin() as db:
                watch = db.scalar(select(Watch).filter_by(product_id=pid))
                watch.last_error = "模拟采集失败"
                db.add(ManualCollection(watch_id=watch.id, request_key="qa", blocked=True, connection={}))
            page.goto(base + "/competitors")
            with sessions() as db:
                title = db.scalar(select(candidates.c.title).filter_by(product_id=pid))
            page.get_by_text(title, exact=True).first.wait_for()
            print("PASS persisted candidate in watch list")
            page.get_by_role("button", name="详情与报告").first.click()
            page.get_by_role("button", name="接管并暂停采集").click()
            archive = page.get_by_role("button", name="确认已结束并核对账单并归档")
            archive.wait_for()
            if page.get_by_role("button", name="立即采集").is_enabled():
                raise RuntimeError("人工接管时仍可采集")
            page.once("dialog", lambda dialog: dialog.accept())
            archive.click()
            page.get_by_text("已归档，仍暂停采集。没有提交新查询。", exact=True).first.wait_for()
            with sessions() as db:
                if db.get(Watch, watch.id).active or db.get(ManualCollection, watch.id):
                    raise RuntimeError("归档状态不符合预期")
            print("PASS intervention and archive without resubmitting")
        page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", action="store_true", help="使用本机已保存的京东搜索回执")
    args = parser.parse_args()
    with database() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            run(url, browser, args.market)
        finally:
            browser.close()

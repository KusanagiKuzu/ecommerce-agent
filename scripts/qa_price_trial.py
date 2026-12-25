"""仅在一次性本机 PostgreSQL 副本通过 Chrome 演练模拟批准，绝不接管常驻站。"""
import argparse
import asyncio
from threading import Event
import os
import re
import secrets
from datetime import date, timedelta

from sqlalchemy import func, select

from qa_stage0 import database, serve, sync_playwright
from qa_jd_orders import open_report


def run(url, browser, market, gap, recover, campaign, conflict, evidence=None, dialogue=None, multi=False, field=False, expired=False):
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
    if dialogue:
        questions = dialogue.transport.questions
        app = create_app(llm=dialogue)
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
    def center(expected):
        tab = browser.new_page(storage_state=page.context.storage_state(), viewport=page.viewport_size)
        tab.goto(base + "/tasks")
        panel = tab.get_by_role("region", name="京东模拟店经营调查")
        panel.locator("summary").filter(has_text=expected).first.wait_for(timeout=10000)
        if market:
            panel.locator("summary").filter(has_text="历史 v1 · 74 → 72 元 · 已替代").click()
            panel.get_by_text("已替代，未执行。", exact=False).first.wait_for(timeout=3000)
        if tab.evaluate("document.documentElement.scrollWidth > innerWidth"):
            raise RuntimeError("任务中心横向溢出")
        if "待批准" in expected:
            panel.get_by_role("link", name="批准 " + (campaign or "73 元") + "草稿").click()
            box = tab.locator("textarea[aria-label]").first
            box.wait_for()
            if box.input_value() != "批准模拟" + (campaign or "调价") + " #1 v2" or close_day(1) != origin:
                raise RuntimeError("确认草稿错误或被自动发送")
        else:
            panel.get_by_role("link", name="继续调查").first.click()
        tab.locator(".markdown-body").filter(has_text="已建立掉单调查").first.wait_for(timeout=10000)
        if "待批准" in expected:
            tab.locator('button[aria-label="发送"]').click()
            tab.locator(".markdown-body").last.filter(has_text="尚未执行").filter(
                has_text="记录时间（北京时间）").wait_for(timeout=20000)
            with sessions() as db:
                if read(db, 1)["status"] != "已批准":
                    raise RuntimeError("未保存确认后的审批")
        tab.close()
        print("PASS center", expected, flush=True)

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
            for _ in range(950 if dialogue else 150):
                with sessions() as db:
                    latest = db.scalar(stmt)
                    if latest and latest > before:
                        answer = db.get(ConversationMessage, latest).content
                        if question.startswith("帮我调查") and "已建立掉单调查" in answer:
                            page.wait_for_timeout(100)
                            continue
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

        if multi:
            send("帮我调查一下通勤350毫升白色款的掉单", "已关联掉单调查")
            send("通勤款库存还够吗", "有多个")
            send("白色", "日末库存")
            page.context.close()
            page = open_report(browser, base, password, 390)
            send("那竞品呢", "暂无该款")
            send("看看黑色款访客", "-176.0")
            send("用模拟竞品A做对照", "有多个")
            with sessions() as db:
                if read(db, 1) or read(db, 2):
                    raise RuntimeError("多案澄清误执行")
            page.goto(base + "/tasks")
            panel = page.get_by_role("region", name="京东模拟店经营调查")
            card = panel.locator("article").filter(has_text=CATALOG[1])
            card.get_by_text("仅调查订单", exact=False).wait_for(timeout=10000)
            if card.get_by_role("link").count() != 1 or page.evaluate("document.documentElement.scrollWidth > innerWidth"):
                raise RuntimeError("其他款出现操作入口或页面溢出")
            card.get_by_role("link", name="继续调查").click()
            page.locator(".markdown-body").filter(has_text=CATALOG[1]).first.wait_for(timeout=10000)
            page.context.close()
            print("PASS multi", flush=True)
            return

        if dialogue:
            send("帮我看看过去3天的经营表现如何？" if field else "最近三天生意怎么样？", "变化最大的商品")
            if field and CATALOG[3] not in page.locator(".markdown-body").last.inner_text():
                raise RuntimeError("未发现目标商品")
            send(questions[0], "转化率变化")
            send(questions[1], "不能据此认定竞品导致掉单")
            if dialogue.transport.calls != 2:
                raise RuntimeError("多轮模型调用计数异常")
        else:
            send("原因不明，继续查", "-176.0")
            send("分析竞品", "不可比")
        if market:
            if not dialogue:
                send("查看京东候选", "结果截断")
            body = page.locator(".markdown-body").last.inner_text()
            if not all(k in body for k in ("报价变更，未启动", "供应商采集失败", "当次未取得价格和促销")):
                raise RuntimeError("缺少本次京东详情失败回执")
            if not dialogue:
                send(f"确认关注并关联京东商品 {pid} #1", "未发起采集或调价")
        if dialogue:
            if field and not all(k in body for k in ("模拟对照", "单件无券", "不可比")):
                raise RuntimeError("真实缺数和模拟样本没有分开呈现")
            send("我现在该怎么应对？" if field else "那接下来应该怎么办？", "维持原价")
            send("用模拟竞品A做对照", "已关联模拟竞品")
            send("给我一份模拟调价方案" if field else "拟一份模拟试价方案", "让利上限")
        else:
            send("确认关联模拟竞品 A #1", "已关联模拟竞品")
            send("提出调价方案", "让利上限")
        if close_day(1) != origin:
            raise RuntimeError("待批准仍推进了日期")
        if expired:
            send("拒绝第1版72元的模拟试价", "已拒绝")
            send("我同意第1版72元的模拟试价", "已拒绝")
            for offset in range(1, 4):
                close_day(offset)
            page.context.close()
            page = open_report(browser, base, password, 390)
            send("请把第1版试价方案改为73元", "维持原价")
            with sessions() as db:
                state = read(db, 1)
                if state["status"] != "已拒绝" or state["version"] != 1 or "effective" in state:
                    raise RuntimeError("已拒绝的方案被过期报价重新激活")
            page.context.close()
            print("PASS rejection and expired quote", flush=True)
            return
        if campaign:
            send("拒绝第1版72元的模拟试价", "已拒绝")
            send(f"提出模拟{campaign}方案", "不叠加")
            send("批准模拟调价 #1 v2", "不匹配")
            center(f"当前 v2 · {campaign} · 待批准")
        elif market:
            if field:
                offer = page.locator(".markdown-body").last.inner_text()
                version = re.search(r"v(\d+)", offer)[1]
                before, price = map(int, re.search(r"模拟试价 (\d+) → (\d+)", offer).groups())
                if "真实竞品价未知" not in offer or before - price < 2:
                    raise RuntimeError("模拟边界或试价区间错误")
                send(f"将第{version}版试价方案调整为{before - 1}元", f"{before} → {before - 1}")
            else:
                send("请把第1版调价方案改成73元", "74 → 73")
            send("同意第1版72元的模拟试价" if dialogue else "批准模拟调价 #1 v1", "不匹配")
            if close_day(1) != origin:
                raise RuntimeError("旧版本错误解除暂停")
            center("当前 v2 · 74 → 73 元 · 待批准")
            send("我同意第2版73元的模拟调价", "尚未执行")
            with sessions() as db:
                if sum(e["status"] == "已批准" for e in read(db, 1)["history"]) != 1:
                    raise RuntimeError("重复批准产生了额外的执行记录")
        else:
            send("批准模拟调价 #1 v1", "尚未执行")
        if field:
            send("帮我调查一下通勤350毫升白色款的掉单", "已关联掉单调查")
            send("这款以前试过什么？", "暂无可引用")
            page.context.set_offline(True)
            if page.evaluate("navigator.onLine"):
                raise RuntimeError("未进入离线状态")
        page.context.close()

    restored = create_app(llm=evidence) if evidence else create_app()
    sessions = restored.state.sessions
    sessions.configure(info={"jd_simulation": True})
    if campaign or conflict:
        close_day(1)
        if conflict:
            with sessions.begin() as db:
                first = db.scalar(select(StoreDaily).filter_by(sku=CATALOG[3], day=origin + timedelta(days=1)))
                if campaign:
                    first.ad_spend -= 2
                else:
                    first.orders += 1
        close_day(2)
        with serve(restored) as base:
            page = open_report(browser, base, password, 390)
            if conflict:
                center("冲突")
                send("核对结算差异", "第1次")
                if campaign:
                    send("确认复核 #1 v2 第1次", "未重新发券或调整预算")
                else:
                    send("确认复核 #1 v1 第1次", "未重启试价")
                center("已复核")
            else:
                center("观察中")
                close_day(3)
                close_day(4)
                center("已到期")
                send("查看经营复盘", "已停止发券" if campaign == "商家券" else "已恢复模拟日预算")
                if campaign == "券与广告组合":
                    body = page.locator(".markdown-body").last.inner_text()
                    if not all(term in body for term in ("已停止发券", "仅评估组合效果", "累计商家券 159 元", "推广费 450 元", "609/720 元")):
                        raise RuntimeError("组合回执缺失")
                    memory = browser.new_page(storage_state=page.context.storage_state(), viewport=page.viewport_size)
                    memory.goto(base + "/tasks")
                    region = memory.get_by_role("region", name="经营经验", exact=True)
                    region.get_by_role("button", name="纠正经验").click()
                    region.get_by_label("复盘意见").fill("需核实推广费")
                    region.get_by_role("button", name="保存意见").click()
                    region.locator("p").filter(has_text="需核实推广费").wait_for(timeout=6000)
                    with sessions.begin() as db:
                        first = db.scalar(select(StoreDaily).filter_by(
                            sku=CATALOG[3], day=origin + timedelta(days=1)))
                        first.ad_spend -= 2
                    close_day(5)
                    center("冲突")
                    send("核对结算差异", "实际推广费")
                    send("确认复核 #1 v2 第1次", "607.00")
                    with sessions() as db:
                        if not read(db, 1).get("experience", {}).get("needs_review"):
                            raise RuntimeError("修订前的复盘未标记为待审核")
                    send("查看经营经验", "暂无可引用")
                    memory.reload()
                    region.get_by_text("旧意见暂停引用", exact=False).wait_for(timeout=6000)
                    region.get_by_role("button", name="复核意见").click()
                    region.get_by_label("复盘意见").fill("已按修订后的推广费复核")
                    region.get_by_role("button", name="保存意见").click()
                    region.locator("p").filter(has_text="已按修订后的推广费复核").wait_for(timeout=6000)
                    send("查看经营经验", "607")
                    memory.close()
                    print("PASS corrected campaign and revalidated memory", flush=True)
            page.context.close()
        return
    if gap or recover:
        from unittest.mock import patch
        from app.services.simulated_store import daily
        with patch("app.services.simulated_store.daily", side_effect=lambda d, origin: (
                r for r in daily(d, origin) if r["sku"] != CATALOG[3])):
            close_day(1)
        with serve(restored) as base:
            page = open_report(browser, base, password, 390)
            center("缺报暂停")
            if recover:
                # 独立的模拟正向场景，补报不改变既有主线的销量或价格。
                from decimal import Decimal
                price = 73 if market else 72
                row = next(r for r in daily(origin + timedelta(days=1), origin) if r["sku"] == CATALOG[3])
                row.update(orders=140, units=145, refunds=0, refund_amount=0, sales=145 * price,
                           logistics_fee=140 * 6, product_cost=37 * 145, platform_fee=Decimal("0.05") * 145 * price)
                with sessions.begin() as db:
                    db.add(StoreDaily(**row))
                close_day(2)
                center("观察中")
                close_day(3)
                close_day(4)
                center("已到期")
                send("查看调价复盘", "变化 +")
                with sessions() as db:
                    trial = read(db, 1)
                    if not trial.get("restored") or sum("已核实原日补报" in e["receipt"]
                                                         for e in trial["history"]) != 1:
                        raise RuntimeError("未正确恢复或重复入账")
                print("PASS simulated positive scenario after backfill")
            else:
                close_day(2)
                center("已停止")
                with sessions() as db:
                    if "超过宽限" not in read(db, 1)["receipt"]:
                        raise RuntimeError("未在宽限结束后停止")
            page.context.close()
        return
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

    from contextlib import nullcontext
    with (evidence.attach(sessions) if evidence else nullcontext()), serve(restored) as base:
        page = open_report(browser, base, password, 390)
        page.locator(".markdown-body").filter(has_text="观察到期").last.wait_for()
        center("已到期")
        if field:
            send("上次试过什么？", "有多个")
            send("白色", "暂无可引用")
            send("那接下来怎么办？", "暂无可引用")
            if "73 元" in page.locator(".markdown-body").last.inner_text():
                raise RuntimeError("白款引用了其他款方案")
            send("黑色款这次调整有效吗？", "已恢复 74 元")
            send("这款以前试过什么？", "试价 73 元")
            evidence.verify(page, sessions)
            with sessions.begin() as db:
                db.scalar(select(StoreMembership).filter_by(store=STORE)).store = "另一家模拟店"
            page.goto(base + "/tasks")
            for suffix in ("", "/experience"):
                empty = page.evaluate("""async suffix => {
                    const response = await fetch('/api/business-tasks/jd' + suffix, {
                        headers: {Authorization: 'Bearer ' + localStorage.getItem('access_token')}
                    })
                    const data = await response.json()
                    return response.ok && Array.isArray(data) && !data.length
                }""", suffix)
                if not empty:
                    raise RuntimeError("跨店仍可查看调查或经验")
            page.context.close()
            page = open_report(browser, base, password, 390)
            page.locator(".markdown-body").filter(has_text="证据的范围或权限").first.wait_for(timeout=10000)
            if page.locator(".markdown-body").filter(has_text=re.compile("试价 73 元|三期订单|让利 324 元")).count():
                raise RuntimeError("跨店仍可回放旧经验")
            page.context.close()
            print("PASS cross-day reentry, scoped experience and revoked history", flush=True)
            return
        if dialogue:
            send("这次试价到底有没有效果？", "自家试价时间不能说明竞品何时调价")
            send("这款以前试过什么？", "试价 73 元")
            page.context.close()
            print("PASS dialogue without typed investigation IDs", flush=True)
            return
        send("查看调价复盘", f"已核实 {origin + timedelta(days=4)} 恢复 74 元")
        send("查看调价记录", "让利上限")
        history = page.locator(".markdown-body").last.inner_text()
        if not all(k in history for k in ("继续观察", "已批准", "恢复 74 元")):
            raise RuntimeError("调价恢复后历史回执不完整")
        if market:
            send("对比调价版本", "v2 · 73 元 · 已到期")
            send("查看调价复盘 #1 v1", "已替代")
            if evidence:
                evidence.verify(page, sessions)
            send("查看经营经验", "不自动调整经营策略")
            memory = browser.new_page(storage_state=page.context.storage_state(), viewport=page.viewport_size)
            memory.goto(base + "/tasks")
            region = memory.get_by_role("region", name="经营经验", exact=True)
            region.get_by_role("button", name="纠正经验").click()
            region.get_by_label("复盘意见").fill("下次需核对节假日影响")
            region.get_by_role("button", name="保存意见").click()
            region.get_by_text("下次需核对节假日影响", exact=False).wait_for(timeout=6000)
            memory.reload()
            region.get_by_text("下次需核对节假日影响", exact=False).wait_for(timeout=6000)
            send("查看经营经验", "人工复盘意见已更新")
            memory.once("dialog", lambda dialog: dialog.accept())
            region.get_by_role("button", name="撤回经验").click()
            region.wait_for(state="detached", timeout=6000)
            memory.close()
            send("查看经营经验", "暂无可引用")
            print("PASS experience corrected and withdrawn", flush=True)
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
                db.add(ManualCollection(watch_id=watch.id, request_key="qa", blocked=False,
                                        task_ref="fake-original", connection={}))
            page.goto(base + "/competitors")
            with sessions() as db:
                title = db.scalar(select(candidates.c.title).filter_by(product_id=pid))
            page.get_by_text(title, exact=True).first.wait_for()
            print("PASS persisted candidate in watch list")
            page.get_by_role("button", name="详情与报告").first.click()
            from contextlib import nullcontext
            from unittest.mock import patch, AsyncMock
            from app.db.models import McpConnection
            from app.integrations.kleardata import KlearData, McpError
            provider = KlearData(McpConnection(id=1, transport="streamable_http", revision="test"))
            provider.client.session = lambda **kw: nullcontext(object())
            provider.run = AsyncMock(side_effect=AssertionError("不能重新提交"))
            failed = {"state": "finished", "completion": {"kind": "failed"},
                      "steps": [{"reason_code": "collection_failed"}]}
            with patch.dict(os.environ, KLEARDATA_READ_ATTEMPTS="3"), \
                    patch("app.routes.competitors.market_provider", return_value=provider), \
                    patch("app.integrations.kleardata._call", new_callable=AsyncMock) as read_task:
                read_task.side_effect = [McpError("模拟断网", error_code="mcp_http_503"), failed]
                page.get_by_role("button", name="立即采集").click()
                page.get_by_role("status").filter(has_text="第 2/3 次").first.wait_for(timeout=8000)
                page.get_by_text("供应商采集失败", exact=False).first.wait_for(timeout=8000)
                provider.run.assert_not_awaited()
                if read_task.await_count != 2 or any(c.args[1] != "task" or
                        c.args[2]["task_ref"] != "fake-original" for c in read_task.await_args_list):
                    raise RuntimeError("只允许读取原任务")
            print("PASS read retry shown and terminal failure stopped")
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
    scenarios = parser.add_mutually_exclusive_group()
    scenarios.add_argument("--field", choices=("offline", "limited"), help="跨日跨款，limited 限两次新模型请求")
    scenarios.add_argument("--expired", action="store_true", help="拒绝后过期报价不能重新提案")
    scenarios.add_argument("--multi", action="store_true", help="验证多款追问与操作隔离")
    scenarios.add_argument("--recover", action="store_true", help="验证模拟正向补报与恢复")
    scenarios.add_argument("--gap", action="store_true", help="验证缺报宽限超时")
    scenarios.add_argument("--campaign", choices=("商家券", "广告预算", "券与广告组合"))
    scenarios.add_argument("--conflict", action="store_true", help="验证结算修订后的人工复核")
    scenarios.add_argument("--evidence", choices=("offline", "replay", "live"), help="本机 MCP 离线验证或已授权单次联测")
    scenarios.add_argument("--dialogue", choices=("offline", "once"))
    scenarios.add_argument("--campaign-conflict", action="store_true")
    args = parser.parse_args()
    dialogue = None
    if args.dialogue or args.field:
        if not args.market:
            parser.error("自然对话需要 --market 本地候选")
        from qa_jd_dialogue import client
        dialogue = client(args.dialogue == "once" or args.field == "limited", field=bool(args.field))
    if args.campaign_conflict:
        args.campaign, args.conflict = "券与广告组合", True
    evidence = None
    if args.field:
        args.evidence = "offline"
    if args.evidence:
        if not args.market:
            parser.error("联测需 --market 历史回执")
        from qa_trial_evidence import TrialEvidence
        if args.evidence == "live":
            from qa_jd_receipt import connection, Settings
            evidence = TrialEvidence(Settings.from_env(), connection())
        else:
            evidence = TrialEvidence(replay=args.evidence == "replay")
    if args.market and (args.campaign or args.conflict):
        parser.error("单项实验和冲突用例只使用独立模拟场景")
    with database() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            run(url, browser, args.market, args.gap, args.recover, args.campaign, args.conflict, evidence, dialogue, args.multi, args.field, args.expired)
        finally:
            browser.close()

"""真实网页验证模拟店巡检、掉单调查和恢复，不使用外部模型或供应商。"""
from jd_site import configure, prepare
from qa_stage0 import login, serve, sync_playwright
from sqlalchemy import func, select

TITLE = "模拟店经营汇报"
FOLLOWUP = "原因不明，继续查"


def open_report(browser, base, password, width):
    page = login(browser, base, password)
    page.set_viewport_size({"width": width, "height": 840})
    page.goto(base + "/assistant")
    page.locator('[title="展开会话历史栏"],[title="收起会话历史栏"]').first.wait_for()
    if page.locator('[title="展开会话历史栏"]').count():
        page.locator('[title="展开会话历史栏"]').click()
    page.get_by_text(TITLE, exact=True).first.click()
    page.locator(".markdown-body").first.wait_for()
    return page


def run(browser, password):
    from app.main import app, create_app
    from app.db.models import Investigation, ConversationSession, ConversationMessage
    from app.agents.tools import ChatTools
    day = prepare(app)
    sessions = app.state.sessions
    tools = ChatTools(sessions)
    for query in (tools.query_sales, tools.query_traffic):
        result = query(days=3)["comparison"]
        print(day, result["previous"], result["current"], flush=True)
    with serve(app) as base:
        page = open_report(browser, base, password, 1366)
        with sessions() as db:
            cid = db.scalars(select(ConversationSession.id).filter_by(title=TITLE)).one()

        def submit(question, expected):
            # 旧消息可能移出可见历史，不能用相同文案出现次数判断新一轮是否已保存。
            stmt = select(func.max(ConversationMessage.id)).filter_by(conversation_id=cid, role="assistant")
            with sessions() as db:
                previous = db.scalar(stmt)
            page.locator("textarea[aria-label]").first.fill(question)
            page.locator('button[aria-label="发送"]').click()
            for _ in range(100):
                with sessions() as db:
                    latest = db.scalar(stmt)
                    if latest and latest > previous:
                        row = db.get(ConversationMessage, latest)
                        if expected not in row.content:
                            raise RuntimeError("新回答未包含预期证据")
                        break
                page.wait_for_timeout(100)
            else:
                raise RuntimeError("未找到本轮已保存的回复")
            last = page.locator(".markdown-body").last.filter(has_text=expected)
            last.wait_for()
            return last.inner_text()

        report = submit("最近三天生意怎么样？", "全店订单变化")
        if not all(k in report for k in ("108/108", result["largest_changes"][0]["sku"], "模拟", str(day))):
            raise RuntimeError("三日经营报告不完整")
        print(report, flush=True)
        submit(FOLLOWUP, "-176.0")
        page.context.close()
    other = create_app()
    prepare(other)
    with serve(other) as base:
        page = open_report(browser, base, password, 390)
        reply = page.locator(".markdown-body").filter(has_text="-176.0").last.inner_text()
        if not all(s in reply for s in ("10000", "9800", "314", "-10.0", "无法认定")):
            raise RuntimeError("掉单证据缺失")
        with other.state.sessions() as db:
            case = db.scalars(select(Investigation).filter_by(alert_type="orders_drop")).one()
            task = db.scalars(select(ConversationSession).where(
                ConversationSession.metadata_json["order_case_id"].as_integer() == case.id)).one()
            msg = db.scalar(select(ConversationMessage).filter_by(conversation_id=task.id))
            if msg.sources[0]["order_case_id"] != case.id:
                raise RuntimeError("任务会话未关联原调查")
            if day > case.date:
                if str(day) not in reply or "跟进（模拟）" not in reply:
                    raise RuntimeError("追问未包含最新经营日")
                for conversation_id in (task.id, db.scalar(select(ConversationSession.id).filter_by(title=TITLE))):
                    # “有新进展吗”也会返回相同正文，排除紧随用户提问的直接回复。
                    messages = db.scalars(select(ConversationMessage).filter_by(
                        conversation_id=conversation_id).order_by(ConversationMessage.id)).all()
                    notices = [m for i, m in enumerate(messages) if m.role == "assistant"
                               and m.content.startswith(f"{day} 跟进（模拟）")
                               and (i == 0 or messages[i - 1].role != "user")]
                    if len(notices) != 1:
                        raise RuntimeError("主动跟进丢失或重复")
        print("PASS desktop, restored mobile, one case", reply)
        page.context.close()


if __name__ == "__main__":
    password = configure()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            run(browser, password)
        finally:
            browser.close()

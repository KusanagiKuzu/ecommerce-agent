"""真实网页验证模拟店巡检、掉单调查和恢复，不使用外部模型或供应商。"""
from jd_site import configure, prepare
from qa_stage0 import login, serve, sync_playwright
from sqlalchemy import select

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
    page.locator(".markdown-body").filter(has_text="500 单").first.wait_for()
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
        reports = page.locator(".markdown-body").filter(has_text="全店订单变化")
        previous = reports.count()
        page.locator("textarea[aria-label]").first.fill("最近三天生意怎么样？")
        page.locator('button[aria-label="发送"]').click()
        report = reports.nth(previous).inner_text()
        if not all(k in report for k in ("108/108", "通勤-500ml-黑", "模拟", str(day))):
            raise RuntimeError("三日经营报告不完整")
        print(report, flush=True)
        replies = page.locator(".markdown-body").filter(has_text="-176.0")
        previous = replies.count()
        page.locator("textarea[aria-label]").first.fill(FOLLOWUP)
        page.locator('button[aria-label="发送"]').click()
        replies.nth(previous).wait_for()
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

"""同站验收。默认仅注入额度不足，--live 才允许一次新问题使用真实模型。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import asyncio
import json
import secrets
from contextlib import contextmanager
from unittest.mock import patch

from jd_site import HOME, configure, prepare
from qa_stage0 import NAME, capped_model, check_balance, check_watch, login, serve, sync_playwright
from check_jd_sample import FOLDER, evidence
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from sqlalchemy import func, select

from app.db.models import ConversationMessage, DailyReport, McpConnection, StoreDaily, Watch
from app.integrations.mcp_client import McpClient, listed_tools
from app.services import business_plans
from app.services.mcp_permissions import metadata
from app.services.tool_policy import descriptor, save_rule

SOURCE = "京东候选历史回放"
QUESTION = "请用外部市场数据查询京东保温杯的历史候选，有几款、截至哪个月、结果是否截断，能确认今天最低价吗？"


class OfflineProbe:
    """让模型在同一批次重复调用，核对第二次是否被服务端拦截。"""
    api_key = ""

    def __init__(self, history):
        self.history = history

    def complete(self, messages, tools=None, **kwargs):
        if self.history and messages[-1]["role"] == "tool":
            sample = json.loads(messages[-1]["content"].split("\n", 1)[1])
            return {"content": f"离线测试，{sample['来源']}，截至{sample['截至']}，"
                               f"{len(sample['候选'])}款，截断={sample['已截断']}，价格{sample['价格']}。"}

        name = next(t["function"]["name"] for t in tools if t["function"]["name"].startswith("mcp_"))
        return {"tool_calls": [{"id": str(i), "type": "function",
                "function": {"name": name, "arguments": "{}"}} for i in range(1 if self.history else 2)]}


async def catalog(conn, tool_name):
    async with McpClient(conn).session(10) as session:
        tool, = await listed_tools(session)
        if tool.name != tool_name:
            raise RuntimeError("不是本机回放工具")
        return descriptor(conn, tool.name, {}, metadata(tool))


@contextmanager
def replay(sessions, history):
    sample = evidence(json.loads((FOLDER / "jd.json").read_text(encoding="utf8")))
    server = FastMCP("JD", stateless_http=True, json_response=True, log_level="ERROR")
    hits = []

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def jd_cup_history() -> dict:
        """读取京东保温杯历史候选、截止月、是否截断与价格字段覆盖。仅本机回放。"""
        hits.append(1)
        if not history:
            return {"error": {"code": "insufficient_credits", "status": 402}}
        return dict(sample, 采集日="2026-12-21", 价格="未取得", 来源="京东历史快照（本机回放）")

    with local_tool(sessions, server, SOURCE, "jd_cup_history"):
        yield hits


@contextmanager
def local_tool(sessions, server, source, tool_name):
    with serve(server.streamable_http_app()) as base:
        with sessions.begin() as db:
            conn = db.scalar(select(McpConnection).filter_by(name=source))
            if conn is None:
                conn = McpConnection(name=source, transport="streamable_http")
                db.add(conn)
            conn.endpoint = base + "/mcp"
            conn.enabled = True
            conn.revision = secrets.token_hex(16)
            db.flush()
            # 仅隔离站的无参回放工具。每次随机端口和新版本，不批准真实服务。
            with ThreadPoolExecutor(1) as pool:
                item = pool.submit(asyncio.run, catalog(conn, tool_name)).result()
            save_rule(db, "", "connection", item, "allow")
        try:
            yield
        finally:
            with sessions.begin() as db:
                db.get(McpConnection, conn.id).enabled = False


def verify(browser, password, live, history):
    from app.main import app, create_app
    if live:
        check_balance(app.state.settings)
    else:
        app = create_app(llm=OfflineProbe(history))
    day = prepare(app)
    sessions = app.state.sessions
    with sessions() as db:
        count = db.scalar(select(func.count()).select_from(StoreDaily))
        watched = db.scalar(select(Watch.id).filter_by(name=NAME))
        print("business day", day, "rows", count, flush=True)
    question = QUESTION if live else ("离线历史验证。" if history else "模拟额度不足。") + QUESTION
    with patch.object(business_plans, "run_once", wraps=business_plans.run_once) as worker:
        with replay(sessions, history) as hits, serve(app) as base:
            page = login(browser, base, password)
            if not watched:
                page.get_by_role("button", name="添加关注商品").first.click()
                page.get_by_placeholder("例如：便携风扇").fill("保温杯")
                page.get_by_placeholder("方便识别的简称").fill(NAME)
                page.get_by_placeholder("https://item.jd.com/...").fill("https://item.jd.com/123456789.html")
                page.get_by_role("button", name="添加关注", exact=True).click()
            check_watch(page)
            page.goto(base + "/assistant")
            page.locator("textarea[aria-label]").first.fill(question)
            with sessions() as db:
                previous = db.scalar(select(func.max(ConversationMessage.id))) or 0
            if live:
                (HOME / "history-query.sent").touch(exist_ok=False)
            page.locator('button[aria-label="发送"]').click()
            for _ in range(480):
                with sessions() as db:
                    row = db.scalar(select(ConversationMessage).filter_by(role="assistant")
                                    .where(ConversationMessage.id > previous))
                    if row:
                        break
                page.wait_for_timeout(250)
            else:
                raise RuntimeError(f"无回答，回放次数 {len(hits)}，先核对回执")
            trace = row.metadata_json.get("trace", [])
            calls = [e for e in trace if e["type"] == "model_end" and e["status"] == "success"]
            tools = [e["tool"] for e in trace if e["type"] == "tool_end"]
            print("model", len(calls), "tokens", sum(c.get("total_tokens", 0) for c in calls),
                  "tools", tools, "hits", len(hits), "worker", worker.call_count, flush=True)
            print(row.content[:600], flush=True)
            if len(hits) != 1 or not worker.call_count or not any(SOURCE in t for t in tools):
                raise RuntimeError("工具调用或计划轮询不符合预期")
            if live and ("未完成" in row.content or not calls):
                raise RuntimeError("缺模型回执")
            page.context.close()
        restarted = create_app()
        prepare(restarted)
        before = worker.call_count
        with serve(restarted) as base:
            page = login(browser, base, password)
            check_watch(page)
            page.goto(base + "/assistant")
            if not page.locator(".markdown-body").count():
                if page.locator('[title="展开会话历史栏"]').count():
                    page.locator('[title="展开会话历史栏"]').click()
                page.get_by_text(question[:10], exact=False).first.click()
            answer = page.locator(".markdown-body").last
            answer.wait_for()
            body = answer.inner_text()
            checks = ("2026", "11", "3", "截断", "价格") if history else ("额度不足", "停止外部查询")
            if not all(k in body for k in checks):
                raise RuntimeError("请复核网页历史回答")
            with restarted.state.sessions() as db:
                if not db.get(DailyReport, day) or worker.call_count <= before:
                    raise RuntimeError("日报或计划未恢复")
                if db.scalars(select(Watch.name)).all() != [NAME]:
                    raise RuntimeError("关注重复")
            print("PASS restored report, watch, plan polling, answer")
            page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()
    password = configure(args.live)
    with sync_playwright() as pw, capped_model():
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            verify(browser, password, args.live, args.history or args.live)
        finally:
            browser.close()

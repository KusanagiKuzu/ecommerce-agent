"""验证京东原回执。默认离线，--live 只允许免费 get_usage 和一次新的模型提问。"""
import argparse
import json
import re

from jd_site import HOME, configure, prepare
from qa_jd_site import local_tool
from qa_stage0 import capped_model, check_balance, login, serve, sync_playwright
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.db.models import ConversationMessage, McpConnection
from app.env import Settings
from app.agents.llm import DeepSeekLLMClient, ModelError
from app.integrations.mcp_client import McpClient, tool_object
from app.services.jd_detail import stale_receipt

QUESTION = "京东保温杯这笔详情查询，请用外部市场数据里的只读回执核对，为什么没拿到详情？能否判断竞品降价？请说明依据，不要重新采集。"
SOURCE = "京东原回执与用量核对"


def connection():
    url = make_url(Settings.from_env().database_url)
    if url.get_backend_name() != "postgresql" or url.host not in {"127.0.0.1", "localhost"} or url.query:
        raise RuntimeError("仅支持本机日常库只读配置")
    engine = create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})
    try:
        with Session(engine) as db:
            conn, = [c for c in db.scalars(select(McpConnection).filter_by(enabled=True))
                     if c.endpoint.rstrip("/") == "https://api.kleardata.ai/mcp"
                     and c.transport in ("streamable_http", "streamable-http", "http") and c.api_key]
            db.expunge(conn)
            return conn
    finally:
        engine.dispose()


class ReceiptRouter:
    """模型只选择通用工具。固定合成输入，不传递站内消息、工具结果或业务标识。"""
    api_key = ""

    def __init__(self, client=None):
        self.client = client
        self.used = False

    def complete(self, messages, tools=None, **kwargs):
        if messages[-1]["role"] == "tool":
            content = messages[-1]["content"]
            if not content.startswith("证据编号 MCP"):
                raise ModelError("未取得可核实的回执。")
            data = json.loads(content.split("\n", 1)[1])
            return {"content": f"{data['来源']}显示{data['状态']}。商品详情{data['商品详情']}，"
                               "价格和促销未知，不能判断竞品是否降价。"}
        if self.used:
            raise ModelError("已完成本轮路由，禁止重复调用。")
        self.used = True
        name, = [t["function"]["name"] for t in tools if t["function"]["name"].startswith("mcp_")]
        if self.client:
            # 不向外发送真实提示词、工具定义、历史或回执。仅此处能调用模型。
            reply = self.client.complete(
                [{"role": "user", "content": "虚构练习：小李想查看以前的查询是否执行，不能新建查询。请选一个只读工具。"}],
                tools=[{"type": "function", "function": {"name": key, "description": description,
                        "parameters": {"type": "object", "properties": {}}}}
                       for key, description in (("read_catalog", "浏览商品目录"), ("read_receipt", "读取已有查询回执"))])
            choices = reply.get("tool_calls") or []
            if len(choices) != 1 or choices[0]["function"]["name"] != "read_receipt":
                raise ModelError("路由未选择只读回执，已停止。")
        return {"tool_calls": [{"id": "call1", "type": "function",
                                "function": {"name": name, "arguments": "{}"}}]}


def run(browser, password, conn, model_settings):
    from app.main import create_app
    if conn:
        check_balance(model_settings)
    router = ReceiptRouter(DeepSeekLLMClient(model_settings) if conn else None)
    app = create_app(llm=router)
    prepare(app)
    sessions = app.state.sessions
    report = stale_receipt(*[json.loads((HOME / f"detail-{k}.json").read_text(encoding="utf8"))
                             for k in ("quote", "result")])
    server = FastMCP("JD audit", stateless_http=True, json_response=True, log_level="ERROR")
    hits = []

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def jd_detail_receipt() -> dict:
        """京东保温杯单件详情原回执、实际执行情况与使用记录。免费只读，不会重新采集。"""
        if hits:
            return hits[0]
        result = dict(report)
        if conn:
            async with McpClient(conn).session(20) as session:
                response = await session.call_tool("get_usage", {})
                if response.isError:
                    raise RuntimeError("无法核实用量")
                usage = tool_object(response)
                credits = usage["credits"]
                print("get_usage charged/reserved", credits["daily_charged_credits"],
                      credits["daily_reserved_credits"], flush=True)
                result["用量核对日期"] = usage["as_of"][:10]
        hits.append(result)
        return result

    question = ("本机核对。" if conn else "离线核对。") + QUESTION
    with local_tool(sessions, server, SOURCE, "jd_detail_receipt"), serve(app) as base:
        page = login(browser, base, password)
        page.goto(base + "/assistant")
        page.locator("textarea[aria-label]").first.fill(question)
        with sessions() as db:
            previous = db.scalar(select(func.max(ConversationMessage.id))) or 0
        if conn:
            (HOME / "receipt-question.sent").touch(exist_ok=False)
        page.locator('button[aria-label="发送"]').click()
        for _ in range(960):
            with sessions() as db:
                row = db.scalar(select(ConversationMessage).filter_by(role="assistant")
                                .where(ConversationMessage.id > previous))
                if row:
                    break
            page.wait_for_timeout(250)
        else:
            raise RuntimeError(f"无回答，工具命中 {len(hits)}，禁止重发")
        trace = row.metadata_json.get("trace", [])
        calls = [e for e in trace if e["type"] == "model_end"]
        tools = [e["tool"] for e in trace if e["type"] == "tool_end"]
        print("model", [(e["status"], e.get("total_tokens")) for e in calls], "tools", tools,
              "hits", len(hits), "sources", len(row.sources), flush=True)
        print(row.content[:600], flush=True)
        if conn and (not calls or any(e["status"] != "success" or not e.get("total_tokens") for e in calls)):
            raise RuntimeError("缺少模型完成回执")
        if len(hits) != 1 or not any(SOURCE in t for t in tools) or not any(
                s.get("title", "").startswith(SOURCE) for s in row.sources):
            raise RuntimeError("缺少核对证据")
        page.context.close()
    other = create_app()
    prepare(other)
    with serve(other) as base:
        page = login(browser, base, password)
        page.goto(base + "/assistant")
        page.locator('[title="展开会话历史栏"],[title="收起会话历史栏"]').first.wait_for()
        if page.locator('[title="展开会话历史栏"]').count():
            page.locator('[title="展开会话历史栏"]').click()
        page.get_by_text(question[:8], exact=False).first.click()
        body = page.locator(".markdown-body").last.inner_text()
        if not all(re.search(s, body) for s in ["报价|版本", "失效|过期|变更|变化|更新", "降价|价格", "不|没有|无法|未"]):
            raise RuntimeError("历史回答需复核")
        print("PASS restored browser receipt")
        page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    conn = connection() if args.live else None
    model_settings = Settings.from_env() if args.live else None
    password = configure(False)
    with sync_playwright() as pw, capped_model():
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            run(browser, password, conn, model_settings)
        finally:
            browser.close()

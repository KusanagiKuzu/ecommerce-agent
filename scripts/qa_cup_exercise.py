"""同站业务问答。仅固定虚构题和虚构工具结果可送往模型，默认离线。"""
import argparse
import json
import re

from jd_site import HOME, configure, prepare
from qa_stage0 import check_balance, check_watch, login, serve, sync_playwright, NAME
from qa_jd_site import local_tool
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from sqlalchemy import select
import httpx

from app.agents.llm import DeepSeekLLMClient, ModelError
from app.db.models import ConversationMessage, Watch
from app.env import Settings

SOURCE = "虚构杯店对照表"
QUESTION = ("虚构杯店诊断。请用外部市场数据工具读取模拟对照表，列出前后两期订单、访客和转化率，"
            "分析订单下降主要体现在哪，能否断定竞品降价？中文简答，注明模拟。")
FIXTURE = {"来源": SOURCE, "前期": "访客2000，订单120，转化率6%",
           "后期": "访客2000，订单80，转化率4%", "竞品": "容量不一致，缺同期价格"}
TOOL = {"type": "function", "function": {"name": "read_comparison", "description": "只读模拟对照表",
        "parameters": {"type": "object", "properties": {}}}}


class Budget:
    def __init__(self):
        self.count = 0

    def post(self, url, **kwargs):
        if url != "https://api.deepseek.com/chat/completions" or self.count >= 2:
            raise ModelError("禁止额外请求")
        self.count += 1
        kwargs["json"]["max_tokens"] = 800
        return httpx.post(url, trust_env=False, **kwargs)


class Exercise:
    api_key = ""

    def __init__(self, client, *, question=QUESTION, fixture=FIXTURE):
        self.question = question
        self.fixture = fixture
        self.client = client
        self.step = 0

    def complete(self, messages, tools=None, **kwargs):
        self.step += 1
        prompt = [{"role": "user", "content": self.question}]
        if self.step == 1 and any(m.get("role") == "user" and self.question in m["content"] for m in messages):
            name, = [t["function"]["name"] for t in tools if t["function"]["name"].startswith("mcp_")]
            if self.client:
                reply = self.client.complete(prompt, tools=[TOOL])
                calls = reply.get("tool_calls") or []
                if (len(calls) != 1 or calls[0]["function"]["name"] != "read_comparison"
                        or json.loads(calls[0]["function"]["arguments"]) != {}):
                    raise ModelError("模型未选择模拟对照表")
            return {"tool_calls": [{"id": "sample", "type": "function",
                    "function": {"name": name, "arguments": "{}"}}]}
        if self.step == 2 and messages[-1]["role"] == "tool":
            evidence = json.loads(messages[-1]["content"].split("\n", 1)[1])
            if evidence != self.fixture:
                raise ModelError("虚构工具结果不一致")
            if self.client:
                # 固定白名单输入，绝不转发站内对话、工具标识或回执原文。
                prompt.append({"role": "assistant", "content": None, "tool_calls": [
                    {"id": "sample", "type": "function", "function": {"name": "read_comparison", "arguments": "{}"}}]})
                prompt.append({"role": "tool", "tool_call_id": "sample",
                               "content": json.dumps(self.fixture, ensure_ascii=False)})
                return self.client.complete(prompt, concise=True)
            if self.question != QUESTION:
                return {"content": "模拟。订单500降至314，获批73元，观察期309单，让利324元，恢复74元。缺同期价格，不能认定竞品降价。"}
            return {"content": "模拟。访客均为2000，订单120降至80，转化率6%降至4%。规格不同，缺价格，无法断定竞品降价。"}
        raise ModelError("禁止重复执行")


def verify(text):
    compact = re.sub(r"[\s,，*]", "", text).replace("％", "%")
    if not all(re.search(p, compact) for p in ("模拟", "2000", "120", "80", r"6(?:\.0+)?%",
            r"4(?:\.0+)?%", "转化", "竞品", "不能|不足|无法|不可|不能够|不支持", "容量|规格|缺|没有")):
        raise RuntimeError("业务结论需要人工核对")


def run(browser, password, settings):
    from app.main import create_app
    budget = Budget()
    if settings:
        check_balance(settings)
    router = Exercise(DeepSeekLLMClient(settings, http_client=budget) if settings else None)
    app = create_app(llm=router)
    prepare(app)
    sessions = app.state.sessions
    server = FastMCP("exercise", stateless_http=True, json_response=True, log_level="ERROR")
    hits = []

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def read_comparison() -> dict:
        """只读虚构杯店模拟经营与竞品对照表。"""
        hits.append(1)
        return FIXTURE

    with local_tool(sessions, server, SOURCE, "read_comparison"), serve(app) as base:
        page = login(browser, base, password)
        check_watch(page)
        page.goto(base + "/assistant")
        question = ("模型实测。" if settings else "离线练习。") + QUESTION
        page.locator("textarea[aria-label]").first.fill(question)
        with sessions() as db:
            previous = db.scalar(select(ConversationMessage.id).order_by(ConversationMessage.id.desc())) or 0
        if settings:
            (HOME / "cup-exercise.sent").touch(exist_ok=False)
        page.locator('button[aria-label="发送"]').click()
        for _ in range(800):
            with sessions() as db:
                row = db.scalar(select(ConversationMessage).filter_by(role="assistant").where(
                    ConversationMessage.id > previous, ConversationMessage.conversation_id.in_(select(ConversationMessage.conversation_id).filter_by(
                        role="user", content=question).where(ConversationMessage.id > previous))))
                if row:
                    break
            page.wait_for_timeout(200)
        else:
            raise RuntimeError(f"未取得回答，工具命中 {len(hits)}，不可重发")
        trace = row.metadata_json.get("trace", [])
        calls = [e for e in trace if e["type"] == "model_end"]
        print("hits", len(hits), "model", [(e["status"], e.get("total_tokens")) for e in calls], flush=True)
        if settings and (len(calls) != 2 or budget.count != 2 or any(
                e["status"] != "success" or not e.get("total_tokens") for e in calls)):
            raise RuntimeError("模型计量缺失")
        if (len(hits) != 1 or not any(s.get("title", "").startswith(SOURCE) for s in row.sources)
                or not any(e["type"] == "tool_end" and SOURCE in e["tool"] for e in trace)):
            raise RuntimeError("工具证据缺失")
        verify(row.content)
        page.context.close()
    restored = create_app()
    prepare(restored)
    with serve(restored) as base:
        page = login(browser, base, password)
        check_watch(page)
        with restored.state.sessions() as db:
            if db.scalars(select(Watch.name).filter_by(name=NAME)).all() != [NAME]:
                raise RuntimeError("关注丢失或重复")
            if db.get(ConversationMessage, row.id).content != row.content:
                raise RuntimeError("历史丢失")
        page.goto(base + "/assistant")
        page.locator('[title="展开会话历史栏"],[title="收起会话历史栏"]').first.wait_for()
        if page.locator('[title="展开会话历史栏"]').count():
            page.locator('[title="展开会话历史栏"]').click()
        page.get_by_text(question[:9], exact=False).first.click()
        verify(page.locator(".markdown-body").last.inner_text())
        page.context.close()
        print("PASS watch, diagnosis and recovery")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-exercise", action="store_true")
    args = parser.parse_args()
    settings = Settings.from_env() if args.approved_exercise else None
    password = configure()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            run(browser, password, settings)
        finally:
            browser.close()

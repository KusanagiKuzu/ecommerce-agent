"""仅用于 qa_price_trial 的隔离模拟订单。模型只能接收核对过的虚构字段。"""
import re
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from sqlalchemy import select

from jd_site import HOME
from qa_cup_exercise import Budget, Exercise
from qa_jd_site import local_tool
from qa_stage0 import check_balance
from app.agents.llm import DeepSeekLLMClient, ModelError
from app.db.models import ConversationMessage
from app.integrations.mcp_client import McpClient, tool_object
from app.services.jd_experience import entries, render_review, review_facts
from app.db.models import Investigation
from app.services.simulated_prices import read

SOURCE = "模拟店经营对照表"
QUESTION = ("请用外部市场数据工具读取模拟店经营对照表，复盘订单下降到试价结束的全过程。"
            "列出三期订单、哪个价格获批、让利和恢复价，说明能否认定竞品降价导致掉单。"
            "注明模拟，中文简答，不执行任何操作。")
EXPECTED = {"模拟": True, "原三日订单": 500, "掉单后三日订单": 314, "观察三日订单": 309,
            "未执行价": 72, "获批价": 73, "恢复价": 74, "让利元": 324, "同期竞品价格": "缺失"}


class TrialEvidence:
    api_key = ""

    def __init__(self, settings=None, conn=None, *, replay=False):
        self.replay = replay
        if replay and (settings or conn):
            raise RuntimeError("回放禁止联网")
        self.budget = Budget()
        self.conn = conn
        self.started = False
        self.hits = 0
        self.usage_ok = False
        self.client = None
        if settings:
            if not conn or (HOME / "trial-evidence.sent").exists():
                raise RuntimeError("禁止重复联测")
            check_balance(settings)
            self.client = DeepSeekLLMClient(settings, http_client=self.budget)

    def complete(self, messages, tools=None, **kwargs):
        if not self.started:
            if not any(m["role"] == "user" and QUESTION in m["content"] for m in messages):
                raise ModelError("仅允许指定复盘问题")
            self.started = True
            if self.client:
                (HOME / "trial-evidence.sent").touch(exist_ok=False)
        # 复用白名单问答器，只替换本脚本的模拟题和已从数据库独立核验的数字。
        result = self.exercise.complete(messages, tools, **kwargs)
        if self.exercise.step == 2:
            draft = result["content"]
            if self.replay:
                log = (HOME / "trial-evidence.log").read_text(encoding="utf8")
                draft = log.split("Synthetic review ", 1)[1].split("PASS model and MCP review", 1)[0].strip()
                if "时间顺序" not in draft:
                    raise RuntimeError("未找到原始模拟回执")
            if self.client:
                print("Synthetic review", draft[:900], flush=True)
            compact = re.sub(r"[\s,*，]", "", draft)
            if not all(re.search(p, compact) for p in ("模拟", "500", "314", "309", "73", "74", "324",
                                                        "竞品", "不能|无法|不足|不可|未能|没有证据")):
                raise ModelError("模型回答缺少必要字段，未通过核对")
            return {"content": render_review(self.facts, checked=bool(self.client or self.replay))}
        return result

    def attach(self, sessions):
        with sessions() as db:
            (entry, _), = entries(db, "admin")
            state = read(db, entry["case_id"])
            self.facts = review_facts(db, db.get(Investigation, entry["case_id"]), state)
            if (entry["version"] != 2 or state["archive"][0]["status"] != "已替代"
                    or state["status"] != "已到期" or not state["restored"]):
                raise RuntimeError("审批或退出证据不全")
            data = {**self.facts, "未执行价": state["archive"][0]["price"]}
            if data != EXPECTED:
                raise RuntimeError("模拟输入超出白名单，禁止发送")
        self.exercise = Exercise(self.client, question=QUESTION, fixture=EXPECTED)
        server = FastMCP("trial", stateless_http=True, json_response=True, log_level="ERROR")

        @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
        async def read_comparison() -> dict:
            """读取模拟店的订单、批准版本和退出结果，不发起采集。"""
            self.hits += 1
            if self.hits != 1:
                raise RuntimeError("禁止重复调用")
            if self.conn:
                async with McpClient(self.conn).session(20, handshake_retries=0) as session:
                    reply = await session.call_tool("get_usage", {})
                    if reply.isError:
                        raise RuntimeError("未取得免费用量回执")
                    credits = tool_object(reply)["credits"]
                    print("get_usage charged/reserved", credits["daily_charged_credits"],
                          credits["daily_reserved_credits"], flush=True)
                    self.usage_ok = True
            return data

        return local_tool(sessions, server, SOURCE, "read_comparison")

    def verify(self, page, sessions):
        with sessions() as db:
            stmt = select(ConversationMessage).filter_by(role="assistant").order_by(ConversationMessage.id.desc())
            previous = db.scalar(stmt).id
        page.locator("textarea[aria-label]").first.fill(QUESTION)
        page.locator('button[aria-label="发送"]').click()
        for _ in range(900):
            with sessions() as db:
                row = db.scalar(stmt)
                if row.id > previous:
                    break
            page.wait_for_timeout(200)
        else:
            raise RuntimeError("回答超时，不重发")
        trace = row.metadata_json.get("trace", [])
        calls = [e for e in trace if e["type"] == "model_end"]
        print("review MCP hits", self.hits, "model", [(e["status"], e.get("total_tokens")) for e in calls],
              "posts", self.budget.count, flush=True)
        if self.client and (not self.usage_ok or self.budget.count != 2 or len(calls) != 2
                            or any(e["status"] != "success" or not e.get("total_tokens") for e in calls)):
            raise RuntimeError("模型或用量回执不全")
        if self.hits != 1 or not any(e["type"] == "tool_end" and SOURCE in e["tool"] for e in trace):
            raise RuntimeError("工具回执不全")
        if "时间顺序" in row.content or "自家试价时间不能说明竞品何时调价" not in row.content:
            raise RuntimeError("因果边界核对失败")
        answer = re.sub(r"[\s,*，]", "", row.content)
        if not all(re.search(p, answer) for p in ["模拟", "500", "314", "309", "73", "74", "324",
                                                 "竞品", "不能|无法|不足|不可|未能|没有证据"]):
            raise RuntimeError("需复核回答，禁止重发")
        page.locator(".markdown-body").last.filter(has_text="324").wait_for(timeout=15000)
        print("PASS receipt-based review", flush=True)

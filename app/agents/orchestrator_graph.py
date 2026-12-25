"""总调度 Agent（OrchestratorGraph） —— 融合原版意图分类/实体抽取/状态机流式分发与国内多平台/KlearData 估价确认工作流。"""
from __future__ import annotations

import asyncio
import inspect
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any, TypedDict

from langgraph.errors import NodeCancelledError
from sqlalchemy import select

from app.agents.agent_status_agent import AGENT_REGISTRY, AgentStatusAgent
from app.agents.amazon_research import (
    AMAZON_DETAIL,
    AMAZON_REVIEWS,
    SHOPEE_SEARCH,
    AmazonResearch,
    amazon_asin,
    quote_followup,
    shopee_site,
)
from app.agents.llm import EVIDENCE_RULES, ModelError, has_tool_markup
from app.agents.finance_recheck import recheck_finance
from app.agents.plan_chat import plan_answer
from app.agents.receipt_guard import evidence_question, guard_answer
from app.agents.product_research_agent import research_context
from app.db.models import DailyReport, Research, Watch
from app.integrations.market_platforms import load_market_platforms
from app.services.chat_evidence import HIDDEN, ReplayAccess
from app.services.competitors import history_items, product_identity
from app.services.tool_policy import PermissionDenied, authorize, descriptor


class OrchestratorState(TypedDict, total=False):
    conversation_id: str
    user_id: str
    user_message: str
    message: str
    materials: str
    intent: str
    entities: dict[str, Any]
    route: str
    task_status: str
    agent_results: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    final_answer: str
    errors: list[str]
    research_context: dict[str, Any]
    workflow_context: dict[str, Any]
    cancel_event: asyncio.Event | None


Executor = Callable[[dict[str, Any]], Awaitable[dict[str, Any]] | dict[str, Any]]

INTENT_ROUTE = {
    "data_query": "chat_graph",
    "unknown": "chat_graph",
    "agent_status": "agent_status",
    "mcp_status": "mcp_status",
    "mcp_raw": "mcp_raw",
    "product_research": "chat_graph",
    "listing_generation": "product_listing",
    "ops_diagnosis": "ops_diagnosis",
    "ads_optimization": "chat_graph",
    "inventory_check": "chat_graph",
    "report_generation": "report_generation",
    "competitor_review": "competitor_review",
    "mcp_query": "chat_graph",
    "amazon_research": "amazon_quote",
}

DATA_METRIC = re.compile(
    r"销量|销售|卖了多少|卖得怎么样|经营数据|营收|订单量|订单数|报价|价格|售价|卖多少钱|多少钱|"
    r"库存|退款|退货|访客|流量|转化|评论|评分|商品详情|产品详情|商品信息|产品信息"
)
SOURCE_OPTIONS = ("查本地经营数据", "查外部市场数据", "指定外部平台")
PLATFORM_REPLY = re.compile(
    r"(?:查(?:一下)?\s*)?(天猫|淘宝|京东|抖音|小红书|拼多多|亚马逊|amazon|shopee|闲鱼)(?:平台|的数据)?",
    re.I,
)
MARKET_TOTAL = re.compile(
    r"全站|大盘|总销量|总销售额|合计销量|全量|月度|年度|同比|环比|月销量|近\s*\d+\s*个月"
)
EXPLICIT_PERIOD = re.compile(
    r"(?:近|过去|最近)\s*\d+\s*(?:天|周|个月|月)|\d{4}[-/年]\d{1,2}|上周|上个月|上月|本月"
)
NON_LOOKUP_QUESTION = re.compile(
    r"怎么(?:样)?(?:才能|能|去|可以)?(?:查|看|获取|用|操作|做|办|排查|诊断|写|提升|提高|优化|增加|改善|解决|算|计算)"
    r"|如何(?:才能|去)?(?:查|看|获取|用|操作|排查|诊断|写|提升|提高|优化|增加|改善|解决|计算)"
    r"|为什么|为啥|啥原因|什么原因|有什么办法|需要什么|能不能查|可以查吗|怎么回事|几点|什么时候"
    r"|是什么意思|的定义|公式是什么|记住|记一下"
)


def _has(text: str, *words: str) -> bool:
    return any(word in text for word in words)


def _check_cancelled(cancel_event: asyncio.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise asyncio.CancelledError("流式生成已取消")


def classify_intent(message: str) -> str:
    text = message.lower().strip()
    amazon_query = _has(text, AMAZON_DETAIL, AMAZON_REVIEWS, "销售趋势", "估算销量") or bool(
        re.search(
            r"(?:查询|查看|获取|估价|查一下|查查|^查)[^。；\n]{0,60}(?:asin|详情|趋势|销量|评论|亚马逊|amazon)",
            text,
        )
    )
    native_amazon = _has(text, AMAZON_DETAIL, AMAZON_REVIEWS) or (
        "kleardata" in text and _has(text, "amazon", "亚马逊", "asin")
    )
    if amazon_query and native_amazon and amazon_asin(message):
        return "amazon_research"
    if re.search(r"\bcommerce\.[a-z0-9_.]+", text) or (
        "mcp" in text
        and _has(text, "请使用", "请用", "本次使用", "通过", "用 mcp", "用mcp")
        and _has(text, "查询", "取数", "估价", "销量", "趋势", "详情", "评论", "运行")
    ):
        return "mcp_query"
    if _has(text, "原始数据", "原始结果", "原始 json", "原始json") and (
        _has(text, "mcp", "刚才", "上次", "上一条") or len(text) <= 12
    ):
        return "mcp_raw"
    if _has(
        text, "工具列表", "工具状态", "有哪些工具", "测试mcp", "测试 mcp", "卖家精灵工具"
    ) or (
        "mcp" in text
        and _has(text, "连接状态", "连上了吗", "接通了吗", "是否启用", "是否连接")
    ):
        return "mcp_status"
    if _has(
        text,
        "几个agent",
        "哪些agent",
        "有什么agent",
        "agent列表",
        "几个 agent",
        "哪些 agent",
        "怎么分工",
        "哪些智能体",
        "几个智能体",
        "智能体列表",
    ):
        return "agent_status"
    copy = r"(?:listing(?!\s*估算)|文案|商品标题|标题|五点|bullet|详情描述|卖点|产品描述|长描述|search terms|后台搜索词)"
    if (
        not _has(text, "怎么写", "如何写", "怎样写", "不要写", "不用写", "不想写", "不用生成")
        and re.search(
            rf"(?:写|生成|改写|润色|优化|做一份|根据刚才关键词生成)(?!\s*(?:唯一)?幂等键)[^\n，。；:]{{0,42}}{copy}"
            rf"|{copy}[^\n，。；:]{{0,8}}(?:改短|改成|润色|优化|生成)",
            text,
        )
    ):
        return "listing_generation"
    if _has(text, "关注商品", "相关商品", "市场商品", "竞品", "竞争对手") and _has(
        text, "快照", "变动", "变化", "调价", "监控", "跟踪"
    ):
        return "competitor_review"
    if (
        not NON_LOOKUP_QUESTION.search(message)
        and (
            _has(text, "总结运营", "运营总结")
            or (
                _has(text, "日报", "周报", "报告")
                and _has(text, "生成", "做一份", "出一份", "写一份", "整理", "汇总", "输出")
            )
        )
    ):
        return "report_generation"
    if _has(
        text,
        "选品",
        "能不能做",
        "能做吗",
        "市场",
        "竞品",
        "相关商品",
        "关注商品",
        "消费者",
        "商品开发",
        "买家评价",
        "推广",
    ):
        return "product_research"
    if _has(text, "acos", "投放", "关键词出价", "cpc", "roas"):
        return "ads_optimization"
    if (
        not NON_LOOKUP_QUESTION.search(message)
        and (
            _has(text, "诊断", "排查", "异常", "下滑", "下降", "掉了", "变差", "暴跌", "飙升")
            or (
                _has(text, "为什么", "原因")
                and _has(text, "退货", "退款", "转化", "库存", "流量", "访客", "订单", "告警", "店铺")
                and not _has(text, "查不到", "没查到", "没有查到", "拉不到", "获取不到")
            )
        )
    ):
        return "ops_diagnosis"
    if _has(text, "库存", "补货", "断货", "可售", "在途", "周转"):
        return "inventory_check"
    if _has(text, "查", "查询", "看一下", "最近", "销量", "销售", "访客", "转化", "利润", "退款", "退货", "sku"):
        return "data_query"
    return "unknown"


def extract_entities(message: str) -> dict[str, Any]:
    entities: dict[str, Any] = {}
    sku = re.search(
        r"(?<![A-Za-z0-9])SKU(?:[-_]?[A-Za-z0-9]+)*(?![A-Za-z0-9])",
        message,
        flags=re.I,
    )
    if sku and len(sku[0]) > 3:
        entities["sku"] = sku[0].upper()

    asin = amazon_asin(message)
    if asin:
        entities["asin"] = asin

    days = re.search(r"(?:最近|近)\s*(\d+)\s*天", message)
    if days:
        entities["days"] = int(days[1])

    keyword = re.search(r"(?:关键词|keyword)\s*[:：]?\s*([^，,。？！?\n]{1,90})", message, flags=re.I)
    if not keyword:
        keyword = re.search(r"(?:为|给)([^，。？！?\n]{2,60}?)(?:写|生成|拟)", message)
    if keyword:
        entities["keyword"] = re.split(
            r"\s*(?:生成|能不能做|能做吗|做个|写一个|写份)", keyword[1], maxsplit=1
        )[0].strip()

    for link in re.findall(r"https?://[^\s，。；]+", message):
        try:
            entities["platform"], entities["product_id"] = product_identity(link)
            break
        except ValueError:
            continue
    return entities


def _apply_data_choice(context: dict[str, Any]) -> dict[str, Any]:
    pending = context.get("workflow_context", {}).get("data_clarification")
    if not (context.get("active_data_choice") and pending):
        return context
    reply = context["message"].strip(" 。！？?!")
    if reply in {SOURCE_OPTIONS[0], "查本地", "本地", "经营表", "查经营表", "查已导入的经营数据"}:
        return {
            **context,
            "message": pending["message"],
            "materials": pending["materials"],
            "data_source": "local",
        }
    if reply in {SOURCE_OPTIONS[2], "选择平台", "更新平台列表"}:
        return {**context, "data_prompt": "platform"}
    if reply in {SOURCE_OPTIONS[1], "查外部", "外部", "外部市场", "用 MCP 查", "用mcp查"}:
        return {**context, "data_prompt": "default_market"}
    platform_id = pending.get("platforms", {}).get(reply)
    named_platform = PLATFORM_REPLY.fullmatch(reply)
    platform_text = named_platform[1] if named_platform else reply
    if reply == "更换站点" and pending["stage"] == "shopee_site" and pending.get("site_options"):
        return {**context, "data_prompt": "shopee_site"}
    if pending["stage"] == "shopee_site" and shopee_site(reply):
        return {
            **context,
            "message": pending["message"],
            "materials": pending["materials"],
            "data_source": "external",
            "shopee_request": True,
            "shopee_country": shopee_site(reply),
            "shopee_query": pending["shopee_query"],
        }
    if (
        pending["stage"] in {"shopee_keyword", "market_keyword"}
        and re.fullmatch(r"[\w .+（）()\-]{1,100}", reply)
        and (reply not in {"不用了", "算了", "谢谢", "取消"} and not named_platform)
    ):
        return {
            **context,
            "message": pending["message"],
            "materials": pending["materials"],
            "data_source": "external",
            "search_platform": pending.get("search_platform", "shopee"),
            "shopee_country": pending.get("shopee_country"),
            "shopee_query": reply,
        }
    if platform_id == "shopee" or platform_text.casefold() == "shopee":
        return {
            **context,
            "message": pending["message"],
            "materials": pending["materials"],
            "data_source": "external",
            "shopee_request": True,
        }
    if (
        platform_id == "amazon" or platform_text.lower() in {"亚马逊", "amazon"}
    ) and not amazon_asin(pending["message"]):
        return {
            **context,
            "message": pending["message"],
            "materials": pending["materials"],
            "data_source": "external",
            "search_platform": "amazon",
        }
    if pending["stage"] == "amazon_product" and amazon_asin(reply):
        message = f"{pending['message']}\n查询范围：亚马逊 ASIN {amazon_asin(reply)}"
        return {
            **context,
            "message": message,
            "materials": pending["materials"],
            "data_source": "external",
        }
    if (
        platform_id
        or named_platform
        or re.fullmatch(r"https?://\S+", reply)
        or (
            pending["stage"] == "platform"
            and (
                re.fullmatch(r"(?:ASIN\s*[:：]?\s*)?B0[A-Z0-9]{8}", reply, re.I)
                or re.fullmatch(r"平台[：:]\s*[\w .+()-]{1,40}", reply)
            )
        )
    ):
        scope = (
            f"{reply}（{platform_id}）"
            if platform_id and platform_id.lower() != reply.lower()
            else reply
        )
        message = f"{pending['message']}\n查询范围：{scope}"
        return {
            **context,
            "message": message,
            "materials": pending["materials"],
            "data_source": "external",
        }
    return context


class OrchestratorGraph:
    """总调度 Agent：意图识别、实体抽取、跨轮研究/文案上下文继承与专业能力路由。"""

    def __init__(
        self,
        *,
        chat_graph,
        sessions: Any = None,
        llm: Any = None,
        memory_service: Any = None,
        operations_agent: Any = None,
        listing_agent: Any = None,
        research_agent: Any = None,
        executors: dict[str, Executor] | None = None,
    ) -> None:
        self.chat_graph = chat_graph
        self.sessions = sessions
        self.llm = llm
        self.memory_service = memory_service
        self.operations_agent = operations_agent
        self.listing_agent = listing_agent
        self.research_agent = research_agent
        self.status_agent = AgentStatusAgent(llm_client=llm) if llm is not None else None
        self.amazon_research = (
            AmazonResearch(sessions, llm) if (sessions is not None and llm is not None) else None
        )
        self.last_state: OrchestratorState | None = None
        self._conversation_research_context: dict[str, dict[str, Any]] = {}
        self._conversation_listing_context: dict[str, dict[str, Any]] = {}

        default_executors: dict[str, Executor] = {}
        if self.status_agent is not None:
            default_executors["agent_status"] = self._agent_status
        if self.llm is not None:
            default_executors["mcp_status"] = self._mcp_status
        if self.memory_service is not None and self.sessions is not None:
            default_executors["mcp_raw"] = self._mcp_raw
        if self.listing_agent is not None:
            default_executors["product_listing"] = self._product_listing
        if self.research_agent is not None:
            default_executors["product_research"] = self._product_research
            default_executors["competitor_review"] = self._competitor_review
        if self.operations_agent is not None and self.sessions is not None:
            default_executors["ops_diagnosis"] = self._ops_diagnosis
        if self.amazon_research is not None:
            default_executors.update(
                {
                    "amazon_quote": self.amazon_research.quote,
                    "amazon_execute": self.amazon_research.execute,
                    "shopee_quote": self.amazon_research.quote_shopee,
                    "market_search_quote": self.amazon_research.quote_search,
                    "amazon_confirm_prompt": self.amazon_research.remind_confirmation,
                    "amazon_progress": self.amazon_research.progress,
                    "data_clarification": self._data_clarification,
                }
            )
        if executors:
            default_executors.update(executors)
        self.executors = default_executors

    # ── 原版 electric 标准流式接口（chat / chat_stream） ──

    async def chat(self, message: str, conversation_id: str = "default") -> str:
        chunks = []
        async for event in self.chat_stream(message, conversation_id):
            if event.get("type") == "token":
                chunks.append(event.get("content", ""))
        return "".join(chunks)

    async def chat_stream(
        self,
        message: str,
        conversation_id: str = "default",
        cancel_event: asyncio.Event | None = None,
    ):
        effective_cancel = cancel_event or asyncio.Event()
        if effective_cancel.is_set():
            return
        state = self._new_state(
            {
                "message": message,
                "conversation_id": conversation_id,
                "cancel_event": effective_cancel,
            }
        )
        self.last_state = state
        self._hydrate_listing_generation_context(state)

        if state["intent"] == "mcp_status" and "mcp_status" not in self.executors:
            state["task_status"] = "completed"
            mcp_context = await self._build_mcp_context()
            if effective_cancel.is_set():
                return
            prompted = (
                f"用户问：{message}\n\n"
                f"以下是当前 MCP 接入情况的真实数据，请根据这些信息用自然语言回复用户：\n"
                f"{mcp_context}"
            )
            stream = self.chat_graph.chat_stream(
                prompted, conversation_id, cancel_event=effective_cancel
            )
            try:
                async for event in stream:
                    if effective_cancel.is_set():
                        break
                    yield event
            finally:
                effective_cancel.set()
                try:
                    await stream.aclose()
                except (asyncio.CancelledError, Exception):
                    pass
            return

        if state["intent"] == "listing_generation" and not (
            state["entities"].get("keyword")
            or state.get("materials")
            or state.get("research_context", {}).get("keyword")
        ):
            state["task_status"] = "failed"
            state["final_answer"] = "请先提供商品资料或关键词，再让我生成商品文案。"
            yield {"type": "token", "content": state["final_answer"]}
            yield {"type": "done", "conversation_id": conversation_id}
            return

        if state["route"] == "chat_graph" or state["route"] not in self.executors:
            stream = self.chat_graph.chat_stream(
                message, conversation_id, cancel_event=effective_cancel
            )
            try:
                async for event in stream:
                    if effective_cancel.is_set():
                        break
                    yield event
            finally:
                effective_cancel.set()
                try:
                    await stream.aclose()
                except (asyncio.CancelledError, Exception):
                    pass
            state["task_status"] = "cancelled" if effective_cancel.is_set() else "completed"
            return

        yield {
            "type": "tool_start",
            "tool": f"orchestrator:{state['route']}",
            "args": state["entities"],
        }
        task = asyncio.create_task(self._run_executor(state))
        try:
            while not task.done():
                if effective_cancel.is_set():
                    task.cancel()
                    state["task_status"] = "cancelled"
                    return
                await asyncio.sleep(0.02)
            result = await task
        except (asyncio.CancelledError, NodeCancelledError):
            effective_cancel.set()
            state["task_status"] = "cancelled"
            if cancel_event is None:
                raise
            return
        except Exception as exc:
            state["task_status"] = "failed"
            state["errors"].append(str(exc))
            yield {"type": "error", "content": f"总调度执行失败: {exc}"}
            yield {"type": "done", "conversation_id": conversation_id}
            return
        finally:
            if not task.done():
                task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

        if effective_cancel.is_set():
            state["task_status"] = "cancelled"
            return

        state["agent_results"].append(result)
        self._remember_in_memory_context(state, result)
        state["final_answer"] = _format_result(result)
        state["task_status"] = "completed"
        yield {
            "type": "tool_end",
            "tool": f"orchestrator:{state['route']}",
            "result": state["final_answer"][:200],
        }
        if not effective_cancel.is_set():
            yield {"type": "token", "content": state["final_answer"]}
            yield {"type": "done", "conversation_id": conversation_id}

    # ── 增强工作台多轮上下文 + 真流式调用入口（ainvoke） ──

    async def _llm_refine_route(self, state: OrchestratorState) -> OrchestratorState:
        """对容易误触发的拦截型路由，结合最近上下文交给大模型二次复核，避免关键词误判打断对话。"""
        route = state.get("route")
        if (
            route not in {"data_clarification", "ops_diagnosis", "product_listing"}
            or state.get("data_prompt")
            or self.llm is None
            or not getattr(self.llm, "api_key", "")
            or not hasattr(self.llm, "complete")
        ):
            return state

        history_tail = [
            f"{'用户' if m.get('role') == 'user' else '助手'}：{str(m.get('content', ''))[:160]}"
            for m in (state.get("history") or [])[-4:]
        ]
        router_prompt = (
            "你是电商运营工作台的意图路由复核器。结合最近对话上下文，判断用户当前消息最合理的处理方式，严格返回 JSON："
            '{"action": "chat" | "data_clarification" | "ops_diagnosis" | "product_listing"}。\n'
            "判定标准：\n"
            '- "chat"（默认首选）：普通问答、追问原因、问方法/教程、讨论策略、吐槽反馈、或结合上文继续聊已知对象/平台时，一律选 "chat"。\n'
            '- "data_clarification"：仅当用户明确要求“现在去查某个具体商品/品类的实时数据”，且结合上文依然完全无法判断要查“自己店铺的本地经营数据”还是“外部电商平台市场数据”时才选。\n'
            '- "ops_diagnosis"：仅当用户明确要求对已导入的“本店经营日报/SKU 数据”执行异常排查诊断时才选。\n'
            '- "product_listing"：仅当用户明确要求“现在直接生成或改写一份商品文案/标题/卖点”时才选。'
        )
        user_payload = {
            "recent_history": history_tail,
            "current_message": state.get("message", ""),
            "candidate_route": route,
        }
        messages = [
            {"role": "system", "content": router_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ]
        try:
            if inspect.iscoroutinefunction(self.llm.complete):
                reply = await self.llm.complete(messages, structured=True, concise=True)
            else:
                reply = await asyncio.to_thread(
                    self.llm.complete, messages, structured=True, concise=True
                )
            raw = str((reply or {}).get("content") or "").strip()
            parsed = json.loads(raw)
            action = str(parsed.get("action") or "").strip()
        except Exception:
            return state

        if action == "chat":
            return {**state, "route": "chat_graph"}
        if action in {"data_clarification", "ops_diagnosis", "product_listing"}:
            return {**state, "route": action}
        return state

    async def ainvoke(
        self,
        context: dict[str, Any],
        *,
        cancel_event: asyncio.Event | None = None,
    ) -> dict[str, Any]:
        effective_cancel = cancel_event if cancel_event is not None else context.get("cancel_event")
        if effective_cancel is not None and context.get("cancel_event") is not effective_cancel:
            context = {**context, "cancel_event": effective_cancel}
        _check_cancelled(effective_cancel)

        clarification = evidence_question(context["message"])
        recheck = ({"answer": clarification, "sources": []} if clarification
                   else await recheck_finance(self.chat_graph, context, effective_cancel))
        if recheck is not None:
            _check_cancelled(effective_cancel)
            if context.get("stream_tokens") and callable(context.get("emit")):
                context["emit"]({"type": "token", "content": recheck["answer"]})
            return recheck

        from app.services.order_investigations import followup
        context.pop("jd_profit_request", None)
        answer = followup(self.sessions, context)
        if request := context.pop("jd_profit_request", None):
            from app.agents.finance_recheck import jd_profit
            answer += "\n\n" + await jd_profit(context, request, effective_cancel)
        if answer is None:
            from app.services.jd_dialogue import route
            direction = await route(self.sessions, context, getattr(self, "jd_router", self.llm))
            _check_cancelled(effective_cancel)
            if direction:
                answer = followup(self.sessions, context, direction=direction)
        if answer is None:
            answer = await plan_answer(self.chat_graph, context, effective_cancel)
        if answer is not None:
            _check_cancelled(effective_cancel)
            sources = context.get("plan_sources", [])
            if sources:
                # 练习站的模型解读可能耗时，发出正文前再次核对授权。
                with self.sessions() as db:
                    access = ReplayAccess(db, context["user_id"])
                    if not access.check_sources(context["conversation_id"], sources):
                        answer, sources = HIDDEN, []
            if context.get("stream_tokens") and callable(context.get("emit")):
                context["emit"]({"type": "token", "content": answer})
            return {"answer": answer, "sources": sources}

        state = self._new_state(context)
        if context.get("skill"):
            # Dedicated role turns must not fall through to an unrestricted executor.
            state.update(route="chat_graph", local_only=True, use_local_tools=True)
            return await self._chat(state, cancel_event=effective_cancel)
        state = await self._llm_refine_route(state)
        _check_cancelled(effective_cancel)
        self.last_state = state

        if state.get("data_prompt") == "default_market" and self.sessions is not None:
            state = await self._default_market_state(state)
            _check_cancelled(effective_cancel)
            self.last_state = state

        if state.get("research_id") and self.sessions is not None:
            with self.sessions() as db:
                row = db.get(Research, state["research_id"])
                if row:
                    state["research_context"] = research_context(db, row)

        self._hydrate_listing_generation_context(state)

        executor = self.executors.get(state["route"])
        if not executor:
            return await self._chat(state, cancel_event=effective_cancel)

        emit = state.get("emit")
        label = str(state["route"])
        if callable(emit):
            emit({"type": "tool_start", "tool": label, "args": state.get("entities", {})})

        _check_cancelled(effective_cancel)
        result = await self._run_executor(state)
        _check_cancelled(effective_cancel)

        if callable(emit):
            emit(
                {
                    "type": "tool_end",
                    "tool": label,
                    "result": str(result.get("summary") or "")[:240],
                }
            )

        if result.get("try_generic_search"):
            platform = state.get("assumed_platform") or state.get("search_platform") or ""
            next_msg = (
                f"{state['message']}\n默认查询平台：{platform}"
                if platform
                else state["message"]
            )
            return await self._chat(
                {**state, "message": next_msg},
                cancel_event=effective_cancel,
            )

        state["agent_results"].append(result)
        state["task_status"] = "completed"
        self._remember_in_memory_context(state, result)
        answer = _format_result(result)
        if has_tool_markup(answer):
            raise ModelError("Agent 未生成可显示的答复，请重新发送问题")

        if state.get("stream_tokens") and callable(emit):
            step = 20
            for i in range(0, len(answer), step):
                _check_cancelled(effective_cancel)
                emit({"type": "token", "content": answer[i : i + step]})
                await asyncio.sleep(0)

        return {
            "answer": answer,
            "sources": result.get("sources", []),
            "tool_results": [*result.get("tool_results", []), {"name": label, "content": answer}],
            "context_update": self._remember_agent_result(state, result),
        }

    def _new_state(self, context: dict[str, Any]) -> OrchestratorState:
        context = _apply_data_choice(context)
        message = context["message"]
        intent = classify_intent(message)
        route = INTENT_ROUTE.get(intent, "chat_graph")
        workflow = context.get("workflow_context", {})

        if re.fullmatch(r"(?:确认执行|确认查询|同意按报价执行)[。！!]?", message.strip()):
            route = "amazon_execute"
        elif context.get("active_quote_id") and quote_followup(message):
            route = "amazon_confirm_prompt"
        elif workflow.get("amazon_tasks") and re.fullmatch(
            r"(?:查看任务进度|查询任务进度|查看任务结果)[。！!]?", message.strip()
        ):
            route = "amazon_progress"

        external = _has(
            message.lower(),
            "mcp",
            "天猫",
            "京东",
            "淘宝",
            "抖音",
            "小红书",
            "竞品",
            "外部",
            "平台",
            "http",
            "市场",
            "选品",
            "消费者",
            "商品开发",
            "公开数据",
            "亚马逊",
            "amazon",
            "asin",
            "shopee",
            "闲鱼",
            "拼多多",
            "关注商品",
            "相关商品",
        )
        internal = _has(
            message.lower(),
            "sku",
            "本店",
            "本地",
            "我店",
            "自家",
            "我家",
            "我的库存",
            "已导入",
            "日报",
            "告警",
        ) or _has(message, "我们店", "店铺", "经营表", "销售表", "导入的", "上传的经营数据")

        # 日常经营复盘常省略“本店”。只在近期时间窗明确且没有外部对象时补全。
        if (not external and not NON_LOOKUP_QUESTION.search(message)
                and re.fullmatch(r"(?:请)?(?:帮我)?(?:(?:分析|看看|看|总结)(?:一下)?)?\s*"
                                 r"(?:最近|近|过去)\s*[一二两三四五六七八九十百\d]+\s*天的?\s*"
                                 r"(?:营业状态|营业情况|经营情况|经营状况|生意)(?:怎么样|如何)?[呢？?。！!]*",
                                 message.strip())):
            internal = True

        source = context.get("data_source")
        if source:
            internal, external = source == "local", source == "external"
            if external and amazon_asin(message) and _has(
                message.lower(), "amazon", "亚马逊", "asin", "b0"
            ):
                route = "amazon_quote"
        elif internal and not _has(
            message.lower(), "mcp", "外部", "市场", "竞品", "关注商品", "相关商品", "公开数据"
        ):
            external = False

        if context.get("watch_id") and intent == "report_generation":
            route = "competitor_review"
        elif context.get("research_id") and intent in {"report_generation", "product_research"}:
            route = "product_research"
        elif (
            intent == "report_generation"
            and workflow.get("research")
            and _has(message, "刚才", "上次", "这份")
        ):
            route = "product_research"
        elif intent == "report_generation":
            route = "chat_graph" if external else "ops_diagnosis"
        elif route == "ops_diagnosis" and external and not internal and not context.get("date"):
            route = "chat_graph"
        elif route == "competitor_review" and not context.get("watch_id"):
            route = "chat_graph"
        elif (
            intent == "unknown"
            and workflow.get("listing")
            and _has(message, "再短", "缩短", "改得", "改成", "重新写")
        ):
            route = "product_listing"

        if self.sessions is not None and (
            context.get("data_prompt")
            or (
                route in {"chat_graph", "ops_diagnosis"}
                and intent in {"unknown", "data_query", "inventory_check", "ops_diagnosis"}
                and not (
                    internal
                    or external
                    or any(context.get(key) for key in ("date", "research_id", "watch_id"))
                )
                and DATA_METRIC.search(message)
                and not NON_LOOKUP_QUESTION.search(message)
            )
        ):
            route = "data_clarification"
        elif context.get("search_platform"):
            route = "market_search_quote"
        elif context.get("shopee_request") or (
            route == "chat_graph"
            and external
            and not internal
            and _has(message.lower(), "shopee", "虾皮")
            and "http" not in message.lower()
            and _has(
                message.lower(), SHOPEE_SEARCH, "搜索", "卖得", "价格", "报价", "销售", "销量"
            )
        ):
            route = "shopee_quote"

        local = (
            source == "local"
            if source
            else internal
            or context.get("date")
            or (not external and intent in {"data_query", "inventory_check", "ops_diagnosis"})
        )
        return {
            **context,
            "conversation_id": context.get("conversation_id", "default"),
            "user_message": message,
            "intent": intent,
            "route": route,
            "entities": extract_entities(message),
            "task_status": "running",
            "agent_results": [],
            "tool_results": [],
            "final_answer": "",
            "errors": [],
            "research_context": workflow.get("research", {}),
            "data_source": source or ("external" if (external and not internal and not context.get("date")) else None),
            "local_only": bool(local and not external),
            "use_local_tools": bool(local),
            "quote_only": _has(message, "先估价", "付费调用前", "付费前", "征得我确认", "报价后确认"),
        }

    async def _run_executor(self, state: dict[str, Any]) -> dict[str, Any]:
        result = self.executors[state["route"]](state)
        if inspect.isawaitable(result):
            result = await result
        result = dict(result)
        if result.get("summary"):
            result["summary"] = guard_answer(str(result["summary"]))
        return result

    async def _chat(
        self,
        state: dict[str, Any],
        cancel_event: asyncio.Event | None = None,
    ) -> dict[str, Any]:
        effective_cancel = cancel_event if cancel_event is not None else state.get("cancel_event")
        _check_cancelled(effective_cancel)
        chat_state = (
            {**state, "cancel_event": effective_cancel}
            if effective_cancel is not None and state.get("cancel_event") is not effective_cancel
            else state
        )
        try:
            result = await self.chat_graph.graph.ainvoke(chat_state)
        except NodeCancelledError as exc:
            raise asyncio.CancelledError("流式生成已取消") from exc
        _check_cancelled(effective_cancel)
        if state.get("assumed_platform"):
            prefix = f"默认查询范围为{state['assumed_platform']}。\n\n"
            result["answer"] = prefix + result["answer"]
        state["task_status"] = "completed"
        result["context_update"] = self._remember_agent_result(state, result)
        return result

    async def _build_mcp_context(self) -> str:
        status_getter = getattr(self.chat_graph, "get_mcp_status", None)
        if status_getter is None:
            return "【MCP 状态】未配置\n当前系统没有接入任何 MCP 服务。"
        status = status_getter()
        if inspect.isawaitable(status):
            status = await status
        if status.get("load_error") and not status.get("mcp_tool_count"):
            return f"【MCP 状态】连接异常\n错误：{status['load_error']}"
        if not status.get("mcp_tool_count"):
            return (
                f"【MCP 状态】当前无已启用外部工具\n"
                f"本地工具数：{status.get('local_tool_count', 0)}\n"
                "可在工作台「MCP 对接」中添加并启用数据源服务。"
            )
        tool_names = "\n".join(f"- {name}" for name in status.get("mcp_tool_names", []))
        return (
            f"【MCP 状态】已连接\n"
            f"本地工具数：{status.get('local_tool_count', 0)}\n"
            f"MCP 工具数：{status.get('mcp_tool_count', 0)}\n"
            f"工具列表：\n{tool_names}"
        )

    def _hydrate_listing_generation_context(self, state: dict[str, Any]) -> None:
        if state["intent"] != "listing_generation":
            return
        conv_id = state.get("conversation_id", "default")
        mem_research = self._conversation_research_context.get(conv_id, {})
        mem_listing = self._conversation_listing_context.get(conv_id, {})
        merged = {**mem_research, **(state.get("research_context") or {})}
        if mem_listing and not merged.get("listing"):
            merged["listing"] = mem_listing.get("listing", {})
        state["research_context"] = merged
        if not state["entities"].get("keyword"):
            kw = merged.get("keyword") or mem_listing.get("keyword")
            if kw:
                state["entities"]["keyword"] = kw

    def _remember_in_memory_context(
        self, state: dict[str, Any], result: dict[str, Any]
    ) -> None:
        conv_id = state.get("conversation_id", "default")
        if state["intent"] == "listing_generation" and result.get("listing"):
            self._conversation_listing_context[conv_id] = {
                "keyword": result.get("keyword") or state["entities"].get("keyword", ""),
                "listing": result.get("listing") or {},
            }
        elif state["intent"] == "product_research":
            self._conversation_research_context[conv_id] = {
                "keyword": result.get("keyword") or state["entities"].get("keyword", ""),
                "raw": result.get("raw") or {},
            }

    async def _data_clarification(self, state: dict[str, Any]) -> dict[str, Any]:
        if state.get("data_prompt") == "platform":
            pending = state["workflow_context"]["data_clarification"]
            platforms = (
                state["available_platforms"]
                if "available_platforms" in state
                else await load_market_platforms(self.sessions)
            )
            summary = (
                "请选择平台，或直接发商品链接。各平台支持的销量、商品详情和评论范围可能不同。"
                if platforms
                else "暂时未获取到可选平台列表，可直接回复平台名称（如「天猫」「抖音」「京东」「小红书」），或直接发商品链接。"
            )
            update = {
                **pending,
                "stage": "platform",
                "options": list(platforms),
                "platforms": platforms,
            }
        elif state.get("data_prompt") == "shopee_site":
            pending = state["workflow_context"]["data_clarification"]
            summary = "请选择要查的 Shopee 站点。"
            update = {**pending, "options": pending["site_options"]}
        else:
            summary = "你想查哪一类数据？"
            update = {
                "message": state["message"],
                "materials": state.get("materials", ""),
                "stage": "source",
                "options": SOURCE_OPTIONS,
            }
        return {"summary": summary, "context_update": {"data_clarification": update}}

    async def _default_market_state(self, state: dict[str, Any]) -> OrchestratorState:
        platforms = await load_market_platforms(self.sessions)
        pending = state["workflow_context"]["data_clarification"]
        original = pending["message"]
        if not platforms:
            return self._new_state(
                {
                    **state,
                    "message": f"{original}\n默认查询范围：外部电商市场（优先查天猫、抖音、小红书等平台）",
                    "materials": pending["materials"],
                    "data_source": "external",
                    "active_data_choice": None,
                    "data_prompt": None,
                }
            )
        by_code = {code: label for label, code in platforms.items()}
        strict = bool(MARKET_TOTAL.search(original) or EXPLICIT_PERIOD.search(original))
        preferred = (
            ("tmall", "douyin", "jd")
            if strict
            else ("tmall", "douyin", "taobao", "jd", "shopee", "amazon")
        )
        asin = amazon_asin(original)
        code = (
            "amazon"
            if asin and "amazon" in by_code
            else next((value for value in preferred if value in by_code), next(iter(by_code)))
        )
        label = by_code[code]
        context = {
            **state,
            "message": original,
            "materials": pending["materials"],
            "data_source": "external",
            "active_data_choice": None,
            "data_prompt": None,
            "assumed_platform": label,
        }
        if code == "amazon" and asin:
            context["message"] = f"{original}\n查询范围：Amazon ASIN {asin}"
        elif not strict and code in {"shopee", "amazon"}:
            context["search_platform"] = code
        else:
            context["message"] = f"{original}\n默认查询平台：{label}（{code}）"
        return self._new_state(context)

    async def _agent_status(self, state: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(self.status_agent.run, state, AGENT_REGISTRY)

    async def _mcp_status(self, state: dict[str, Any]) -> dict[str, Any]:
        status = await self.chat_graph.get_mcp_status()
        return {
            "summary": await asyncio.to_thread(
                self.llm.generate,
                EVIDENCE_RULES + "只按当前检测到的 MCP 工具目录和连接错误解释连接状态。",
                {"question": state["user_message"], "mcp_status": status},
            )
        }

    async def _mcp_raw(self, state: dict[str, Any]) -> dict[str, Any]:
        args = {"conversation": state["conversation_id"]}
        try:
            await authorize(descriptor(None, "read_mcp_cache", args), args)
        except PermissionDenied as exc:
            return {"summary": str(exc), "sources": []}
        with self.sessions() as db:
            raw = self.memory_service.get_mcp_raw(db, state["conversation_id"])
        return {
            "summary": "可以展开查看本会话上次 MCP 查询的原始数据。"
            if raw
            else "本会话还没有保存 MCP 查询结果。",
            "sources": raw,
        }

    async def _product_listing(self, state: dict[str, Any]) -> dict[str, Any]:
        context = dict(state.get("research_context") or {})
        previous = state.get("workflow_context", {}).get("listing", {})
        if (
            previous
            and not state["entities"].get("keyword")
            and not state.get("materials")
            and not state.get("research_id")
        ):
            context.update(
                listing=previous["listing"],
                keyword=previous.get("keyword") or context.get("keyword"),
                product_context=previous.get("product_context"),
            )
        if state.get("materials"):
            context["product_context"] = state["materials"]
        default_platform = previous.get("platform", "通用") if context.get("listing") else "通用"
        state["platform"] = next(
            (name for name in ("天猫", "京东", "抖音", "小红书") if name in state["message"]),
            default_platform,
        )
        result = await asyncio.to_thread(self.listing_agent.run, state, research_context=context)
        if result.get("listing"):
            result["sources"] = [
                {"ref": source["ref"], "title": context.get("keyword")}
                for source in context.get("sources", [])
            ]
            result.update(
                platform=state["platform"], product_context=context.get("product_context")
            )
        return result

    async def _product_research(self, state: dict[str, Any]) -> dict[str, Any]:
        result = await asyncio.to_thread(
            self.research_agent.run, state, research_context=state["research_context"]
        )
        result["sources"] = [
            {"ref": row["ref"], "title": result.get("keyword")}
            for row in result.get("sources", [])
        ]
        return result

    async def _ops_diagnosis(self, state: dict[str, Any]) -> dict[str, Any]:
        args = {"date": str(state.get("date") or "latest")}
        try:
            await authorize(descriptor(None, "read_daily_report", args), args)
        except PermissionDenied as exc:
            return {"summary": str(exc), "sources": []}
        with self.sessions() as db:
            query = select(DailyReport).order_by(DailyReport.day.desc()).limit(1)
            row = db.scalar(
                query.where(DailyReport.day == state["date"]) if state.get("date") else query
            )
        if row is None:
            try:
                result = await self.chat_graph.graph.ainvoke({**state, "local_only": True})
            except NodeCancelledError as exc:
                raise asyncio.CancelledError("流式生成已取消") from exc
            return {
                "summary": result["answer"],
                "sources": result["sources"],
                "tool_results": result.get("tool_results", []),
            }
        result = await asyncio.to_thread(
            self.operations_agent.run,
            row.data,
            question=state["message"],
            sku=state["entities"].get("sku"),
        )
        sources = [{"ref": f"日报{row.day}", "title": "运营日报"}] if result["diagnoses"] else []
        return {"summary": result["report"], "sources": sources}

    async def _competitor_review(self, state: dict[str, Any]) -> dict[str, Any]:
        args = {"watch_id": state.get("watch_id")}
        try:
            await authorize(descriptor(None, "query_competitor_watches", args), args)
        except PermissionDenied as exc:
            return {"summary": str(exc), "sources": []}
        with self.sessions() as db:
            watch = db.get(Watch, state["watch_id"])
            rows = history_items(db, watch.id, limit=25) if watch else []
        if not rows:
            return {"summary": "该商品还没有采集快照。"}
        answer = await asyncio.to_thread(
            self.research_agent.analyze_competitors,
            {"question": state["message"], "product": watch.name, "history": rows},
        )
        return {
            "summary": answer,
            "sources": [{"ref": f"关注商品{watch.id}", "title": watch.name}],
        }

    @staticmethod
    def _remember_agent_result(state: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        updated = dict(result.get("context_update", {}))
        if state.get("data_source"):
            updated.setdefault("data_clarification", None)
        if state.get("assumed_platform") and updated.get("amazon_quotes"):
            pending = updated.get("data_clarification") or {
                "message": state["message"],
                "materials": state.get("materials", ""),
                "stage": "source",
                "options": [],
            }
            updated["data_clarification"] = {
                **pending,
                "options": [*pending["options"], SOURCE_OPTIONS[2]],
            }
        if state.get("research_id") and state.get("research_context", {}).get("sources"):
            updated["research"] = state["research_context"]
        elif state["intent"] == "product_research":
            evidence = [item for item in result.get("sources", []) if item.get("raw")]
            if evidence:
                updated["research"] = {
                    "keyword": state["entities"].get("keyword") or state["message"][:100],
                    "kind": "market",
                    "sources": evidence,
                }
        if result.get("listing"):
            updated["listing"] = {
                field: result.get(field)
                for field in ("keyword", "listing", "platform", "product_context")
            }
        return updated


def _format_result(result: dict[str, Any]) -> str:
    summary = str(result.get("summary") or "").strip()
    if not summary:
        raise ModelError("Agent 未返回实际执行结果")
    lines = [summary]
    evidence = result.get("evidence") or []
    if evidence:
        lines.extend(["", "【依据】", *(str(item) for item in evidence[:6])])
    actions = result.get("actions") or result.get("recommended_actions") or []
    if actions:
        lines.extend(["", "【建议动作】", *(str(item) for item in actions[:6])])
    return guard_answer("\n".join(lines))

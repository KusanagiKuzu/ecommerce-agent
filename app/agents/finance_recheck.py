"""经营日报重查。范围来自本轮明确指令、上条单一工具来源或获准读取的调查。"""
import asyncio
import re
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import select

from app.agents.receipt_guard import UNVERIFIED, needs_fresh_data
from app.agents.tools import finance_window
from app.db.models import ConversationMessage, Investigation, User
from app.services.chat_evidence import HIDDEN, ReplayAccess, case_matches
from app.services.tool_policy import PermissionDenied, authorize, current, descriptor, digest, evaluate, execution

_PREFIX = r"(?:请)?(?:帮我)?(?:重新查(?:询)?|再查|重查|再帮我查|重新核对|再核对)(?:一下)?\s*"
_DAY = r"\d{4}-\d{2}-\d{2}"
_METRIC = r"(?:经营数据|经营日报|推广费(?:占比)?|销售额)"
_EXPLICIT = re.compile(
    _PREFIX + rf"(?:店铺\s*(?P<store>[\w.-]+)|(?P<shop>[\w.-]+)店)\s+"
    rf"(?:SKU(?:\s*[:：]\s*|\s+))?(?P<sku>[\w.-]+)\s+(?P<start>{_DAY})"
    rf"(?:\s*(?:至|到|~)\s*(?P<end>{_DAY}))?\s*(?:的)?{_METRIC}", re.I
)
_CASE = re.compile(_PREFIX + r"广告调查\s*[#＃]?\s*([1-9]\d{0,8})\s*(?:的)?" + _METRIC)
_REPEAT = re.compile(_PREFIX + rf"(?:同一商品|这个商品|该商品)?(?:的)?(?:{_METRIC})?")
SCOPE_HELP = ("仅凭整店汇总不能判断单品缺数。请明确店铺、商品和日期，"
         "例如「重查 A店 JKT01 2026-12-08 的推广费」或「重查广告调查 #1 的经营数据」。")
_DENIED = "无法核实本次数据，请检查店铺访问权限和财务查询授权。"


def _platform(turn, store):
    from app.routes.investigations import allowed_stores

    with turn.sessions() as db:
        user = db.scalar(select(User).filter_by(username=turn.owner, is_active=True))
        return allowed_stores(db, user).get(store) if user else None


async def _permission(turn, name, args):
    item = descriptor(None, name, args)
    if not callable(turn.emit):
        # 普通 HTTP 回复不能在请求中展示交互式审批。
        with turn.sessions() as db:
            if evaluate(db, turn, item, digest(args)) != "allow":
                raise PermissionDenied(_DENIED)
    return await authorize(item, args)


def _cancel(event):
    if event and event.is_set():
        raise asyncio.CancelledError


def _case_scope(db, turn, case_id):
    from app.services.business_plans import read

    plan = read(db, turn.owner, case_id)
    if not plan or not case_matches(plan, db.get(Investigation, case_id)):
        raise PermissionDenied(_DENIED)
    first = date.fromisoformat(plan["date"])
    days = plan["days"]
    return dict(store=plan["store"], sku=plan["sku"], platform=plan["platform"],
                start=(first - timedelta(days=days)).isoformat(),
                end=(first + timedelta(days=days - 1)).isoformat()), plan["round"]


def _prior(turn, context, replay):
    # 仅接受服务端提供的相邻消息编号，不能从历史文字、材料或模型回复恢复权限。
    with turn.sessions() as db:
        access = ReplayAccess(db, turn.owner)
        row = db.get(ConversationMessage, context["prior_message_id"])
        if (not row or row.conversation_id != turn.conversation or row.role != "assistant"
                or len(row.sources or []) != 1 or not row.sources[0].get("finance_scope")):
            raise PermissionDenied(_DENIED)
        if replay:
            content = access.content(row, replay=True)
            if content == HIDDEN:
                raise PermissionDenied(_DENIED)
            return {"answer": content, "sources": row.sources}
        if not access.allowed(row):
            raise PermissionDenied(_DENIED)
        return row.sources[0]


def _render(report, scope):
    actual = report.get("scope") or {}
    if (report.get("source") != "store_daily" or not report.get("exact_sku")
            or any(str(actual.get(key)) != value for key, value in scope.items())):
        return {"answer": UNVERIFIED, "sources": []}
    title = (f"经营日报 · {scope['store']}（{scope['platform']}）· {scope['sku']} · "
             f"{scope['start']} 至 {scope['end']}")
    lines = [f"本轮新查本地{title}。"]
    if any(not scope["start"] <= row["day"] <= scope["end"] for row in report["daily"]):
        return {"answer": UNVERIFIED, "sources": []}
    if not actual["row_count"]:
        lines.append("这段时间没有该商品的经营日报记录，不能当作零。")
    else:
        lines.append(f"范围内最新数据日为 {actual['latest_data_date']}。")
        for row in report["daily"]:
            sales, spend, ratio = row["sales"], row["ad_spend"], row["spend_share"]
            share = f"{ratio:.2%}" if ratio is not None else ("销售额为零，无法计算" if sales == 0 else "缺数")
            lines.append(f"{row['day']} 销售额 {sales if sales is not None else '缺数'}，"
                         f"推广费 {spend if spend is not None else '缺数'}，占总销售额 {share}。")
        if actual["missing_days"]:
            lines.append("未找到该商品日报的日期为 " + "、".join(actual["missing_days"]) + "。")
    lines.append("经营推广费不能代替广告归因花费，也不能证明预算有过调整。")
    return {"answer": "\n\n".join(lines),
            "sources": [{"ref": "本地1", "title": title, "finance_scope": scope}]}


async def jd_profit(context, request, cancel):
    """仅对本轮服务端已确定的模拟店两期范围申请一次财务读取。"""
    from app.db.models import ConversationSession, StoreDaily
    from app.metrics.calculator import calculate_finance_metrics
    from app.services.simulated_store import CATALOG, STORE, clock

    turn = current.get()
    denied = "未获财务读取授权，不能核算净利润和净利率。销售额还没有扣除成本和费用。"
    if (not turn or turn.owner != context["user_id"] or turn.conversation != context["conversation_id"]
            or not turn.sessions.kw.get("info", {}).get("jd_simulation") or context.get("skill")):
        return denied
    sku = request.get("sku", "")
    first, last = date.fromisoformat(request["start"]), date.fromisoformat(request["end"])
    if (request["store"] != STORE or request["platform"] != "jd" or (sku and sku not in CATALOG)
            or last - first != timedelta(days=5)):
        return UNVERIFIED
    args = dict(store=STORE, platform="jd", sku=sku, start_date=str(first), end_date=str(last))
    scope = dict(store=STORE, platform="jd", sku=sku, start=str(first), end=str(last))
    source = dict(ref="query_finance", title="模拟店利润核算", finance_scope=scope,
                  evidence_tool="query_finance", evidence_args=args)
    try:
        permission = await _permission(turn, "query_finance", args)
        _cancel(cancel)
        with execution(permission), turn.sessions() as db:
            session = db.get(ConversationSession, turn.conversation)
            if (not session or session.user_id != turn.owner
                    or not ReplayAccess(db, turn.owner).check_sources(
                        turn.conversation, [*context["plan_sources"], source])):
                return denied
            if (str(db.scalar(select(clock.c.through))) != request.get("through", request["end"])
                    or sku and (session.metadata_json or {}).get("jd_dialogue") != request["focus"]):
                return "等待期间调查或经营日已变化，请重新指定范围。"
            items = (sku,) if sku else CATALOG
            rows = db.scalars(select(StoreDaily).filter_by(store=STORE, platform="jd").where(
                StoreDaily.sku.in_(items), StoreDaily.day.between(first, last))).all()
            context["plan_sources"].append(source)
            result = []
            for index, label in enumerate(("前期", "近期")):
                days = {first + timedelta(days=3 * index + i) for i in range(3)}
                part = [row for row in rows if row.day in days]
                if len(part) != len(items) * 3 or len({(r.day, r.sku) for r in part}) != len(part):
                    result.append(label + "日报不全，无法核算")
                    continue
                metrics = calculate_finance_metrics(part)
                profit, margin = metrics["net_profit"], metrics["net_margin"]
                if profit is None:
                    result.append(label + "销售、退款、成本或费用缺数，无法核算")
                    continue
                rate = f"{margin:.2%}" if margin is not None else "销售额为零，无法计算"
                gross = metrics["gross_profit"]
                gross_rate = metrics["gross_margin"]
                gross_percent = f"{gross_rate:.2%}" if gross_rate is not None else "无法计算"
                result.append(f"{label}净利润 {profit:.2f} 元，净利率 {rate}，"
                              f"毛利 {gross:.2f} 元，毛利率 {gross_percent}")
            return (f"{sku or '全店'}（模拟），" + "。".join(result)
                    + "。净利润已扣退款、货品成本、推广、平台和物流费用，净利率按净利润除以销售额计算。")
    except (PermissionDenied, HTTPException):
        return denied


async def recheck_finance(graph, context, cancel):
    message = context["message"].strip().rstrip("。！？!?")
    replay = message in {"回看上次经营数据", "查看上次经营数据", "回放上次经营数据"}
    if not replay and not needs_fresh_data(message):
        return None
    explicit, case = _EXPLICIT.fullmatch(message), _CASE.fullmatch(message)
    previous = context.get("prior_finance_scope")
    repeat = _REPEAT.fullmatch(message)
    finance_followup = context.get("prior_has_finance") and (
        repeat or re.search(r"商品|单品|SKU|[A-Za-z]+\d+|同一|原来|上次|这天", message, re.I)
    )
    if not (explicit or case or finance_followup
            or re.search(r"推广费|销售额|经营日报|经营数据|广告调查|预算|广告归因|单品缺数", message)):
        return None
    if not (explicit or case or repeat or replay):
        return {"answer": UNVERIFIED + " " + SCOPE_HELP, "sources": []}
    turn = current.get()
    skill = context.get("skill")
    if not turn or (skill and "query_finance" not in skill["tools"]):
        return {"answer": _DENIED, "sources": []}
    case_id = int(case[1]) if case else None
    try:
        if not explicit and not case:
            if not previous:
                return {"answer": SCOPE_HELP, "sources": []}
            prior = _prior(turn, context, replay)
            if replay:
                return prior
            # 旧的调查日报仅记录商品和日期，无法证明仍是同一轮。
            if not prior.get("evidence_tool"):
                return {"answer": SCOPE_HELP, "sources": []}
            case_id = prior.get("case_id")
        if explicit:
            store = explicit["store"] or explicit["shop"]
            scope = dict(store=store, platform=_platform(turn, store), sku=explicit["sku"],
                         start=explicit["start"], end=explicit["end"] or explicit["start"])
        elif case_id:
            if not getattr(graph, "plans_enabled", False) or (skill and skill["id"] != "builtin:ad-audit"):
                return {"answer": _DENIED, "sources": []}
            read_args = {"case_id": case_id}
            permission = await _permission(turn, "read_plan", read_args)
            _cancel(cancel)
            with execution(permission), turn.sessions() as db:
                scope, number = _case_scope(db, turn, case_id)
            if not case and (scope != previous or number != prior.get("round")):
                return {"answer": "调查轮次或查询范围已变化，请先查看最新调查，再明确要重查的日期。", "sources": []}
        else:
            scope = previous
        if not scope or not all(scope.get(k) for k in ("store", "sku", "start", "end")):
            return {"answer": SCOPE_HELP, "sources": []}
        if not scope.get("platform") and not explicit:
            return {"answer": SCOPE_HELP, "sources": []}
        if not scope.get("platform") or (not explicit and _platform(turn, scope["store"]) != scope["platform"]):
            return {"answer": _DENIED, "sources": []}
        finance_window(start_date=scope["start"], end_date=scope["end"])
        args = dict(store=scope["store"], platform=scope["platform"], sku=scope["sku"],
                    start_date=scope["start"], end_date=scope["end"])
        permission = await _permission(turn, "query_finance", args)
        _cancel(cancel)
        with execution(permission):
            if _platform(turn, scope["store"]) != scope["platform"]:
                return {"answer": _DENIED, "sources": []}
            emit = context.get("emit")
            if callable(emit):
                emit({"type": "tool_start", "tool": "重查单品经营日报", "args": args})
            report = await asyncio.to_thread(graph.chat_tools.query_finance, **args)
            _cancel(cancel)
            if _platform(turn, scope["store"]) != scope["platform"]:
                return {"answer": _DENIED, "sources": []}
            with turn.sessions() as db:
                item = descriptor(None, "query_finance", args)
                if evaluate(db, turn, item, digest(args)) == "deny":
                    return {"answer": _DENIED, "sources": []}
                if case_id:
                    if evaluate(db, turn, descriptor(None, "read_plan", read_args), digest(read_args)) == "deny":
                        return {"answer": _DENIED, "sources": []}
                    if _case_scope(db, turn, case_id) != (scope, number):
                        return {"answer": UNVERIFIED, "sources": []}
            result = _render(report, scope)
            if result["sources"]:
                result["sources"][0].update(evidence_tool="query_finance", evidence_args=args)
            if case_id and result["sources"]:
                result["sources"][0].update(case_id=case_id, round=number)
                first = date.fromisoformat(scope["start"])
                last = date.fromisoformat(scope["end"])
                middle = first + timedelta(days=((last - first).days + 1) // 2)
                result["answer"] = (
                    f"广告调查 #{case_id} 第 {number} 轮的基期为 {first} 至 {middle - timedelta(days=1)}，"
                    f"观察期为 {middle} 至 {last}。\n\n" + result["answer"]
                )
            if callable(emit):
                emit({"type": "tool_end", "tool": "重查单品经营日报", "result": result["answer"][:240]})
            return result
    except (PermissionDenied, HTTPException):
        return {"answer": _DENIED, "sources": []}
    except (TimeoutError, ValueError):
        return {"answer": UNVERIFIED, "sources": []}

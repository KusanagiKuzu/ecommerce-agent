"""经营日报重查。范围来自本轮明确指令、上条单一工具来源或获准读取的调查。"""
import asyncio
import re
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import select

from app.agents.receipt_guard import UNVERIFIED, needs_fresh_data
from app.agents.tools import finance_window
from app.db.models import User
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


async def _case_scope(turn, case_id, cancel):
    from app.services.business_plans import read

    args = {"case_id": case_id}
    permission = await _permission(turn, "read_plan", args)
    _cancel(cancel)
    with execution(permission), turn.sessions() as db:
        plan = read(db, turn.owner, case_id)
    if not plan:
        return None
    first = date.fromisoformat(plan["date"])
    days = plan["days"]
    return dict(store=plan["store"], sku=plan["sku"], platform=plan["platform"],
                start=(first - timedelta(days=days)).isoformat(),
                end=(first + timedelta(days=days - 1)).isoformat())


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


async def recheck_finance(graph, context, cancel):
    message = context["message"].strip().rstrip("。！？!?")
    if not needs_fresh_data(message):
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
    if not (explicit or case or repeat):
        return {"answer": UNVERIFIED + " " + SCOPE_HELP, "sources": []}
    turn = current.get()
    skill = context.get("skill")
    if not turn or (skill and "query_finance" not in skill["tools"]):
        return {"answer": _DENIED, "sources": []}
    try:
        if explicit:
            store = explicit["store"] or explicit["shop"]
            scope = dict(store=store, platform=_platform(turn, store), sku=explicit["sku"],
                         start=explicit["start"], end=explicit["end"] or explicit["start"])
        elif case:
            if not getattr(graph, "plans_enabled", False) or (skill and skill["id"] != "builtin:ad-audit"):
                return {"answer": _DENIED, "sources": []}
            scope = await _case_scope(turn, int(case[1]), cancel)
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
            result = _render(report, scope)
            if case and result["sources"]:
                first = date.fromisoformat(scope["start"])
                last = date.fromisoformat(scope["end"])
                middle = first + timedelta(days=((last - first).days + 1) // 2)
                result["answer"] = (
                    f"广告调查 #{case[1]} 的基期为 {first} 至 {middle - timedelta(days=1)}，"
                    f"观察期为 {middle} 至 {last}。\n\n" + result["answer"]
                )
            if callable(emit):
                emit({"type": "tool_end", "tool": "重查单品经营日报", "result": result["answer"][:240]})
            return result
    except (PermissionDenied, HTTPException):
        return {"answer": _DENIED, "sources": []}
    except (TimeoutError, ValueError):
        return {"answer": UNVERIFIED, "sources": []}

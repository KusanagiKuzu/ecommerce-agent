"""模拟店多轮调查。模型可选只读方向，不能生成业务指令或改变调查对象。"""
import asyncio
import json
import re
from datetime import timedelta

from sqlalchemy import select

from app.db.models import ConversationSession, Investigation, StoreDaily
from app.services.chat_evidence import ReplayAccess
from app.services.simulated_store import CATALOG, STORE, clock, comparison

TOPICS = {"diagnosis", "inventory", "market", "experience", "options", "review", "progress"}
PROMPT = """本会话正在调查模拟店订单下降。根据上轮方向和用户这句话选择一个只读方向。
只返回 JSON 对象，唯一字段 topic。diagnosis 表示流量、转化或订单原因，inventory 表示库存、缺货，
market 仅表示同行或竞品的价格与促销，experience 表示历史经验，options 表示下一步建议，
review 表示实验效果复盘，progress 表示最新进展。无关、歧义或要求修改时用 unknown。"""


def product_filter(text):
    """None 表示没有指定商品。多属性取交集，冲突时不猜测。"""
    styles = {sku.split("-")[0] for sku in CATALOG if sku.split("-")[0] in text}
    sizes = {n + "ml" for n in re.findall(r"(?<![0-9])([0-9]{2,5})\s*(?:ml|毫升)", text, re.I)}
    colors = set(re.findall(r"(?<!明)([黑白蓝红绿粉灰紫黄橙棕银金])(?=色|款|杯|的|[，。？? ]|$)", text))
    colors.update(sku[-1] for sku in CATALOG if sku.lower() in text.lower())
    if not (styles or sizes or colors):
        return None
    if any(len(group) > 1 for group in (styles, sizes, colors)):
        return set()
    return {sku for sku in CATALOG for style, size, color in [sku.split("-")]
            if (not styles or style in styles) and (not sizes or size in sizes) and (not colors or color in colors)}


def scope(meta, cases, day):
    """模型响应只适用于发起该次追问时的调查集合与上下文。"""
    return (day, sorted((c.id, c.sku, c.date, c.status) for c in cases),
            meta.get("order_case_id"), meta.get("jd_dialogue"), meta.get("jd_pending"))


def focus(meta, cases, day):
    last = meta.get("jd_dialogue", {})
    if last.get("day") != str(day):
        return None
    return next((case for case in cases if case.id == last.get("case") and case.sku == last.get("sku")), None)


OTHER = r"竞品|同行|对手|别人家|同款.*(?:价|券)|隔壁|别家|对家|友商|其他店铺|京东候选"
PERIOD = r"\d{4}[-年]|\d+月|[昨今前]天|上周|本周|上月|本月|[一二三四五六七八九十两\d]+(?:天|日|周|个月)"


def other_period(text):
    return re.search(PERIOD, re.sub(r"(?:最近|过去|近)[三3]天", "", text))


def store_overview(text):
    return (re.search("最近|近期|这几天|近[三3]天", text)
            and re.search("店铺|全店|店里|小店", text)
            and re.search("生意|经营|营业|整体表现", text)
            and not other_period(text)
            and not re.search(OTHER + "|利润|收益|价格|批准|确认|执行|修改", text)
            and product_filter(text) is None)


def local_topic(text):
    if re.fullmatch(r"(?:好的?|同意|可以|批准|就按这个|按你说的|照办|执行吧)[。！!]?", text):
        return "clarify"
    if re.search(r"预算", text) and re.search(r"动过|改过|调过|调整过|改了|动了|调了|变了|改动|有没有变|是否调整|恢复了吗|变动", text):
        return "budget"
    if re.search(r"批准|同意|执行|确认|停止|撤回|拒绝|提交|修改|关联|改成|改为|调到|降到", text):
        return None
    for topic, pattern in (
        ("explain", r"不明白|不理解|没[听看]懂|看不懂|说人话|说简单|重复.*(?:说|答|对话|之前|内容)|又是一样"),
        ("compare", r"[两二三四五几多2345](?:种|个|款).*商品|[两二三四五几多2345]款|各款|京东候选|^(?:自家|店里的)[。？?]?$"),
        ("experience", r"以前.*(?:试|做|经验|效果)|历史经验|上次.*(?:教训|经验|试过)"),
        ("review", r"(试价|这次|实验|方案|调整).*(效果|复盘|管用|有用|值得|赚了|有效)"),
        ("market", r"竞品|同行|对手|别人家|同款.*(?:价|券)"),
        ("profit", r"利润|收益|赚了多少|赚多少钱|毛利|净利"),
        ("basket", r"每单件数|每单.*几件|件单价|成交均价|订单.*件数|件数.*订单|每件.*多少钱|价格|售价|单价|销量|销售额|卖了多少"),
        ("inventory", r"库存|缺货|断货|没货"),
        ("options", r"接下来.*(?:做|办)|怎么办|什么建议|什么方案|怎么应对|怎么改善"),
        ("progress", r"好转|恢复了|新进展|进展如何"),
        ("diagnosis", r"流量|访客|转化|下单率|掉单|订单.*(?:少|降|跌|掉)|继续查|接着查|查一下原因|原因不明|为什么.*(?:少|下降|下滑)|怎么.*(?:少了|下滑)|什么原因|再查查|接着分析"),
    ):
        if re.search(pattern, text):
            if topic in ("basket", "profit") and re.search(OTHER, text):
                return "market"
            return topic
    return None


async def route(sessions, context, llm):
    if (not getattr(sessions, "kw", {}).get("info", {}).get("jd_simulation")
            or context.get("skill")):
        return None
    text = context["message"].strip()
    if not text or len(text) > 240 or re.search(r"批准|同意|确认|执行|提交|撤回|停止|拒绝", text):
        return None
    from app.services.order_investigations import sources
    with sessions() as db:
        session = db.get(ConversationSession, context["conversation_id"])
        if not session or session.user_id != context["user_id"]:
            return None
        meta = session.metadata_json or {}
        if not (meta.get("jd_main") or meta.get("order_case_id")):
            return None
        query = select(Investigation).filter_by(owner=session.user_id, store=STORE, platform="jd",
            alert_type="orders_drop").where(Investigation.status.in_(("processing", "needs_data")))
        if meta.get("order_case_id"):
            query = query.where(Investigation.id == meta["order_case_id"])
        cases = db.scalars(query).all()
        day = db.scalar(select(clock.c.through))
        if not day or not cases:
            return None
        if meta.get("jd_pending"):
            return None
        target = focus(meta, cases, day)
        last = meta.get("jd_dialogue", {})
        if target is None and len(cases) == 1 and last.get("case") in (None, cases[0].id):
            target = cases[0]
        if not target or not ReplayAccess(db, session.user_id).check_sources(
                session.id, sources(target, day)):
            return None
        context["jd_route_scope"] = scope(meta, cases, day)
        case_id = target.id
        prior = last.get("topic") if last.get("day") == str(day) and last.get("case") == case_id else None
        if prior not in TOPICS:
            prior = None
    if not getattr(llm, "api_key", ""):
        if re.search(r"隔壁|别家|对家|友商|其他店铺", text):
            return case_id, "market"
        if re.search(r"来逛|掏钱|进店|成交率|没人买|下单的人", text):
            return case_id, "diagnosis"
        return None
    messages = [{"role": "system", "content": PROMPT},
                {"role": "user", "content": json.dumps({"prior": prior, "question": text}, ensure_ascii=False)}]
    try:
        result = await asyncio.to_thread(llm.complete, messages, structured=True, concise=True)
        parsed = json.loads(result["content"])
        if (isinstance(parsed, dict) and set(parsed) == {"topic"} and parsed["topic"] in TOPICS
                and not result.get("tool_calls")):
            return case_id, parsed["topic"]
    except Exception:
        if getattr(llm, "limited_routing", False):
            return case_id, "unavailable"
        return case_id, "unknown"
    if getattr(llm, "limited_routing", False):
        return case_id, "unknown"
    return None


def basket(db, case):
    """用调查原两期复核店内成交结构，不将销售额除以订单数当成单件价。"""
    periods = comparison(db, case.date, 3, case.sku, columns=("orders", "units", "sales"))
    old, new = periods["previous"], periods["current"]
    prefix = (f"{STORE} · {case.sku}，{old['start']} 至 {old['end']} 对比 "
              f"{new['start']} 至 {new['end']}。")
    if any(not p.get("orders") or not p.get("units") or p.get("sales") is None for p in (old, new)):
        return prefix + "日报缺失或分母为零，暂不能核对每单件数与成交均价。"
    orders = new["orders"] - old["orders"]
    units = new["units"] - old["units"]
    return (prefix + f"订单 {old['orders']} → {new['orders']}（{orders:+d} 单），"
            f"售出 {old['units']} → {new['units']}（{units:+d} 件）。"
            f"销售额 {old['sales']:.2f} → {new['sales']:.2f} 元，每单件数 {old['units'] / old['orders']:.2f} → {new['units'] / new['orders']:.2f}，"
            f"成交均价（销售额 ÷ 售出件数）{old['sales'] / old['units']:.2f} → "
            f"{new['sales'] / new['units']:.2f} 元。均价不能证明挂牌价或每笔成交价是否变动。"
            + ("订单减少但售出件数增加，建议先按单件和多件订单分组核对，避免把掉单当成销量同步下降。"
               if orders < 0 < units else "这些汇总数据不能确定单件订单和多件订单各占多少。"))


def options(db, case, day):
    label = f"{STORE} · {case.sku}。"
    periods = comparison(db, day, 3, case.sku, columns=("orders", "visitors", "units", "sales"))
    old, new = periods["previous"], periods["current"]
    if not new.get("visitors") or not old.get("visitors") or not new.get("units"):
        return label + "最近两期数据不足，建议维持原价，先补齐订单、访客和成交额。"
    if new["orders"] >= old["orders"]:
        return label + "最近三日订单未继续下降，先观察，不建议扩大投入。"
    expected = new["visitors"] * old["orders"] / old["visitors"]
    focus = ("先检查流量来源与推广变化" if old["orders"] - expected > expected - new["orders"]
             else "先核查详情页、配送和优惠条件对下单转化的影响")
    note = label + focus + "。缺少可比报价时建议维持原价。"
    if case.sku != CATALOG[3] or day > case.date + timedelta(days=2) or new["sales"] != new["units"] * 74:
        return note + "当前款式、价格或报价时效不满足模拟实验条件。"
    return note + "可用模拟竞品 A 做对照，再拟定试价、商家券或广告方案。未改价或花费。"


def inventory(db, case, context):
    source = dict(context["plan_sources"][0], evidence_tool="query_inventory", ref="query_inventory",
                  title="模拟店库存日报")
    if not ReplayAccess(db, context["user_id"]).check_sources(context["conversation_id"], [source]):
        return "库存读取未获授权，无法判断是否缺货。"
    context["plan_sources"].append(source)
    rows = db.scalars(select(StoreDaily).filter_by(store=STORE, platform="jd", sku=case.sku).where(
        StoreDaily.day.between(case.date - timedelta(days=2), case.date)).order_by(StoreDaily.day)).all()
    if len(rows) != 3 or any(row.stock is None or row.stock < 0 for row in rows):
        return "掉单期库存日报不完整，暂不能排除缺货。"
    lowest = min(rows, key=lambda r: r.stock)
    conclusion = "存在日末售罄记录，需核查缺货时段。" if not lowest.stock else "日末未见售罄，仍需分时记录排除日内断货。"
    return f"{case.sku} 掉单期三日日末库存最低 {lowest.stock} 件（{lowest.day}）。{conclusion}"

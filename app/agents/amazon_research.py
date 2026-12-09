import asyncio
import hashlib
import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from uuid import uuid4

from sqlalchemy import select

from app.agents.llm import ModelError, has_tool_markup
from app.db.models import McpConnection
from app.integrations.kleardata import (
    MCP_QUERY_CREDIT_LIMIT, KlearData, approval_digest, approval_requested, approval_upper_bound,
    is_failover_error, market_providers, native_records, run_with_failover, should_try_next_provider,
    supports_market_tools,
)
from app.integrations.mcp_client import McpClient, McpError, listed_tools, tool_object
from app.services.competitors import SHANGHAI

AMAZON_DETAIL = "commerce.amazon.product.detail"
AMAZON_REVIEWS = "commerce.amazon.product.reviews"
AMAZON_SEARCH = "commerce.amazon.product.search"
SHOPEE_SEARCH = "commerce.shopee.product.search"
TAOBAO_SEARCH = "commerce.taobao.product.search"
SHOPEE_SITES = {
    "VN": "越南", "ID": "印尼", "SG": "新加坡", "TH": "泰国",
    "MY": "马来西亚", "TW": "台湾", "PH": "菲律宾", "BR": "巴西",
}
COUNTRIES = {"US", "GB", "DE", "FR", "IN", "CA", "JP", "ES", "IT", "MX", "AE", "AU", "BR", "SA"}
ACTIVE_STATES = {"queued", "running", "cancel_requested"}
CONFIRM_GUIDE = "请点击「确认查询」，或回复「确认执行」。"


def quote_followup(message):
    return re.fullmatch(r"(?:继续|继续查询|继续执行|下一步|用默认的?|按默认的?|怎么确认(?:费用)?|如何确认(?:费用)?)[。！？?!]?", message.strip())


def amazon_asin(message):
    asin = re.search(r'(?:\bASIN\s*[:：]?\s*|/dp/|"product"\s*:\s*")([A-Z0-9]{10})\b', message, re.I)
    if not asin:
        asin = re.search(r"\b(B0[A-Z0-9]{8})\b", message, re.I)
    return asin[1].upper() if asin else None


def amazon_operations(message):
    lowered = message.lower()
    detail = AMAZON_DETAIL in lowered or any(word in message for word in ("详情", "销售", "销量", "趋势"))
    reviews = AMAZON_REVIEWS in lowered or bool(re.search(
        r"(?:查询|获取|查看|汇总|查)[^，。；\n]{0,80}评论(?!请使用|应使用)", message,
    ))
    return ([AMAZON_DETAIL] if detail or not reviews else []) + ([AMAZON_REVIEWS] if reviews else [])


def shopee_site(message):
    if message.strip().startswith(("不查", "别查", "取消")):
        return None
    match = re.fullmatch(r"(?:Shopee\s*)?([a-z]{2})", message.strip(" 。！!?？"), re.I)
    if match and match[1].upper() in SHOPEE_SITES:
        return match[1].upper()
    for code, label in SHOPEE_SITES.items():
        if message.strip(" 。！!?？") == label or re.search(
            rf"(?:Shopee\s+|站点\s*[：:]?\s*){code}(?![A-Z0-9])|{code}站|{label}站", message, re.I,
        ):
            return code
    return None


def shopee_keyword(message):
    explicit = re.search(r"(?:关键词|品牌|keyword)\s*[:：]\s*([^，,。？！?\n]{1,100})", message, re.I)
    if explicit:
        return explicit[1].strip()
    country = shopee_site(message)
    if country:
        label = SHOPEE_SITES[country]
        message = re.sub(rf"\bShopee\s+{country}\b|{label}站(?:（{country}）)?|{country}站", " ", message, flags=re.I)
    product = re.match(
        r"\s*(?:(?:那|你|请|再|帮我|我想|想|能不能|能否|麻烦|用|通过|Shopee|查找|查询|查看|看一下|看看|查一下|搜索|查|一下)\s*)*"
        r"(?P<keyword>[\w .+（）()\-]{1,48}?)(?:产品|商品|的)?\s*"
        r"(?:(?:的|最近|近期|近\s*\d+\s*天|过去\s*\d+\s*天|当前)\s*)*"
        r"(?:销量|销售|卖得|价格|报价|售价|表现|卖了多少)", message, re.I,
    )
    return product["keyword"].strip() if product else None


def amazon_country(message):
    country = re.search(r'"country"\s*:\s*"([A-Z]{2})"|(?:Amazon|亚马逊|站点)\s*[：:]?\s*([A-Z]{2})\b', message, re.I)
    if country:
        return (country[1] or country[2]).upper()
    for label, code in (("美国", "US"), ("英国", "GB"), ("日本", "JP"), ("德国", "DE"), ("加拿大", "CA")):
        if f"{label}站" in message:
            return code
    return None


def _inputs(message, operation, contract):
    country = amazon_country(message)
    if country and country not in COUNTRIES:
        raise McpError("该 Amazon 站点不在商品任务支持范围内")
    inputs = {"product": amazon_asin(message), "country": country or "US"}
    if operation == AMAZON_DETAIL:
        properties = contract.get("input_schema", {}).get("properties", {})
        inputs["include_trends"] = "true"
        days = re.search(r"(?:最近|近)\s*(\d+)\s*天", message)
        end = datetime.now(SHANGHAI).date()
        start = end - timedelta(days=(min(15, max(1, int(days[1]))) if days else 15) - 1)
        if {"QueryTrendStartDt", "QueryTrendEndDt"}.issubset(properties):
            inputs.update(QueryTrendStartDt=start.isoformat(), QueryTrendEndDt=end.isoformat())
    return inputs


class AmazonResearch:
    def __init__(self, sessions, llm):
        self.sessions = sessions
        self.llm = llm

    async def quote(self, state):
        message = state["message"]
        operations = amazon_operations(message)
        matched_sources, issues = await self._find_sources(operations, message)
        if not matched_sources:
            summary = "未能从启用的 MCP 确认当前账号可用的 Amazon 商品查询能力。"
            return {"summary": "\n".join([summary, *issues]),
                    "context_update": {"amazon_quotes": []}}
        quotes, problems = [], []
        for operation in operations:
            quote = None
            op_err = None
            for connection, contracts in matched_sources:
                try:
                    inputs = _inputs(message, operation, contracts[operation])
                    quote = await self._estimate(state, connection, operation, inputs)
                except McpError as exc:
                    op_err = exc
                    continue
                if quote is not None:
                    break
            if quote is None:
                problems.append(
                    f"{_label(operation)}暂时无法获取范围。{op_err}"
                    if op_err is not None
                    else f"{_label(operation)}当前暂无可用数据。"
                )
                continue
            quotes.append(quote)
        if not quotes:
            return {"summary": "\n".join(problems),
                    "context_update": {"amazon_quotes": []}}
        lines = [f"ASIN {amazon_asin(message)} · {quotes[0]['input']['country']}"]
        for quote in quotes:
            values = quote["input"]
            dates = f"（{values['QueryTrendStartDt']} 至 {values['QueryTrendEndDt']}）" if "QueryTrendStartDt" in values else ""
            lines.append(f"{_label(quote['operation'])}{dates}")
        lines.extend(problems)
        total_credits = sum(item["credits"] for item in quotes)
        if total_credits > 10000:
            return {"summary": "本次查询数据范围过大，请缩小时间或商品范围后重试。", "context_update": {"amazon_quotes": []}}
        if total_credits > MCP_QUERY_CREDIT_LIMIT:
            lines.append("当前查询数据量较大，采集耗时可能较长，是否继续查询？")
        lines.append(CONFIRM_GUIDE)
        return {"summary": "\n".join(lines), "context_update": {"amazon_quotes": quotes}}

    async def quote_shopee(self, state):
        return await self.quote_search({**state, "search_platform": "shopee"})

    async def quote_search(self, state):
        message = state["message"]
        platform = state["search_platform"]
        operation = {"shopee": SHOPEE_SEARCH, "amazon": AMAZON_SEARCH, "tmall": TAOBAO_SEARCH,
                     "taobao": TAOBAO_SEARCH}[platform]
        country = (state.get("shopee_country") or shopee_site(message)) if platform == "shopee" else None
        query = state.get("shopee_query") or state["entities"].get("keyword") or shopee_keyword(message)
        if not query:
            try:
                raw = await asyncio.to_thread(
                    self.llm.generate,
                    '只从用户原问题复制要搜索的品牌或商品名称，保留明确指定的型号和品类。用 JSON {"query": "原文"} 返回，无明确对象时返回 null。',
                    {"question": message}, structured=True,
                )
                value = json.loads(raw).get("query")
                if isinstance(value, str) and value.strip() and value.strip().casefold() in message.casefold():
                    query = value.strip()
            except (ModelError, ValueError, AttributeError):
                pass
        if not query:
            update = {"message": message, "materials": state.get("materials", ""), "stage": "market_keyword",
                      "options": [], "shopee_country": country, "search_platform": platform}
            return {"summary": "要查哪个品牌或商品？", "context_update": {"data_clarification": update}}

        query = re.sub(r"联想|\blenovo\b", "Lenovo", query.strip(), flags=re.I)
        matched_sources, issues = await self._find_sources([operation], message)
        if not matched_sources:
            return {"summary": "\n".join([f"当前 MCP 未返回可用的{_label(operation)}能力。", *issues]),
                    "try_generic_search": bool(state.get("assumed_platform"))}
        connection, contracts = matched_sources[0]
        assumed = False
        update = {}
        if platform == "shopee":
            schema = contracts[operation].get("input_schema") or {}
            sites = (schema.get("properties") or {}).get("country", {}).get("enum", [])
            if not sites:
                return {"summary": "当前 MCP 没有返回可用的 Shopee 站点。"}
            if country and country not in sites:
                options = [f"{SHOPEE_SITES.get(site, site)}站（{site}）" for site in sites]
                update = {"message": message, "materials": state.get("materials", ""), "stage": "shopee_site",
                          "options": options, "shopee_query": query}
                return {"summary": "指定的 Shopee 站点当前不可用。请选择其他站点。",
                        "context_update": {"data_clarification": update}}
            assumed = country is None
            preference = state["workflow_context"].get("shopee_country")
            country = country or next((site for site in (preference, "TW", "SG") if site in sites), sites[0])
            title = f"Shopee {SHOPEE_SITES.get(country, country)}站"
            inputs = {"country": country, "query": query}
            if not assumed:
                update["shopee_country"] = country
            update["data_clarification"] = {
                "message": message, "materials": state.get("materials", ""), "stage": "shopee_site",
                "options": ["更换站点"], "shopee_query": query,
                "site_options": [f"{SHOPEE_SITES.get(site, site)}站（{site}）" for site in sites],
            }
        elif platform == "amazon":
            explicit = amazon_country(message)
            country = explicit or "US"
            if country not in COUNTRIES:
                return {"summary": "该 Amazon 站点不在当前商品搜索范围内。"}
            assumed = explicit is None
            title = f"Amazon {country} 站"
            inputs = {"country": country, "query": query}
        else:
            title = "天猫商品搜索" if platform == "tmall" else "淘宝商品搜索"
            inputs = {"keyword": query, "tmall": platform == "tmall"}
        scope = f"{title} · {query} · 1 页商品样本"
        if assumed or state.get("assumed_platform"):
            scope = f"默认按 {scope} 查询"
        quote = None
        last_exc = None
        for cand_conn, _cand_contracts in matched_sources:
            try:
                quote = await self._estimate(state, cand_conn, operation, inputs)
            except McpError as exc:
                last_exc = exc
                continue
            if quote:
                break
        if not quote:
            if last_exc is not None:
                return {"summary": f"{scope}。暂时无法查询。{last_exc}"}
            return {"summary": f"{scope}。当前暂无可查询的数据。"}
        if quote["credits"] > 10000:
            return {"summary": "本次查询数据范围过大，请缩小范围后重试。"}
        large_hint = "\n当前查询数据量较大，采集耗时可能较长，是否继续查询？" if quote["credits"] > MCP_QUERY_CREDIT_LIMIT else ""
        basis = ("\n销量使用 Shopee 返回的近 30 天商品估算。"
                 if platform == "shopee" and re.search(r"销量|销售|卖得|卖了", message) else "")
        return {"summary": f"{scope}{basis}{large_hint}\n{CONFIRM_GUIDE}",
                "context_update": {**update, "amazon_quotes": [quote]}}

    async def _estimate(self, state, connection, operation, inputs):
        identity = json.dumps([state["request_key"], connection.id, operation, inputs], sort_keys=True)
        key = hashlib.sha256(identity.encode()).hexdigest()
        provider = KlearData(connection)
        data = await provider.run(operation, inputs, key, credits=0)
        if _error_code(data) == "approval_stale":
            data = await provider.find_approval(operation, key)
        ticket = {"operation": operation, "input": inputs, "idempotency_key": key,
                  "connection_id": connection.id, "revision": connection.revision, "source": connection.name}
        return _quoted_ticket(ticket, data)

    async def remind_confirmation(self, state):
        pending = state["workflow_context"]["amazon_quotes"]
        credits = sum(quote["credits"] for quote in pending)
        if credits > 10000:
            return {"summary": "本次查询数据范围过大，请缩小范围后重试。", "context_update": {"amazon_quotes": []}}
        return {"summary": f"原查询仍在等待确认。\n{CONFIRM_GUIDE}",
                "context_update": {"amazon_quotes": pending}}

    async def execute(self, state):
        context = state["workflow_context"]
        pending = context.get("amazon_quotes", [])
        if not pending or not state.get("active_quote_id"):
            return {"summary": "上一条回复没有待确认的查询，请重新发送需求。"}
        total_needed = sum(item["credits"] for item in pending)
        if total_needed > 10000:
            return {"summary": "本次查询数据范围过大，请缩小范围后重试。", "context_update": {"amazon_quotes": []}}
        ceiling = max(MCP_QUERY_CREDIT_LIMIT, total_needed) - total_needed
        results, submitted, problems = [], [], []
        for quote in pending:
            label = _label(quote["operation"])
            spent_cap = quote["credits"]
            provider = None
            data = None
            primary_exc: McpError | None = None
            try:
                provider = self._saved_provider(quote)
                data, spent_cap = await self._submit_confirmed(provider, quote, quote["credits"] + ceiling)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                primary_exc = exc if isinstance(exc, McpError) else McpError(str(exc) or type(exc).__name__)
                data = {"error": {"code": "mcp_error", "message": str(exc)}}

            if should_try_next_provider(data):
                with self.sessions() as db:
                    try:
                        all_available = market_providers(db)
                    except McpError:
                        all_available = []
                backups = [
                    p for p in all_available
                    if provider is None or p.reference != provider.reference
                ]
                if backups:
                    try:
                        fb_provider, fb_data = await run_with_failover(
                            backups,
                            quote["operation"],
                            quote["input"],
                            uuid4().hex,
                            credits=quote["credits"] + ceiling,
                        )
                        if approval_requested(fb_data):
                            fb_upper = approval_upper_bound(fb_data)
                            fb_digest = approval_digest(fb_data)
                            if fb_upper is not None and fb_upper <= quote["credits"] + ceiling and fb_digest:
                                fb_data = await fb_provider.run(
                                    quote["operation"],
                                    quote["input"],
                                    uuid4().hex,
                                    credits=fb_upper,
                                    digest=fb_digest,
                                )
                                spent_cap = fb_upper
                        if not is_failover_error(fb_data):
                            provider, data, primary_exc = fb_provider, fb_data, None
                            quote = {
                                **quote,
                                "connection_id": fb_provider.reference["id"],
                                "revision": fb_provider.reference["revision"],
                            }
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        pass

            if primary_exc is not None and is_failover_error(data):
                problems.append(f"{label}：{primary_exc}。")
                continue
            ceiling -= max(0, spent_cap - quote["credits"])
            if data.get("error"):
                code = _error_code(data)
                reason = {
                    "insufficient_credits": "外部数据源暂时不可用，请联系管理员检查",
                    "idempotency_conflict": "同一请求正在处理中，请稍后重试",
                    "permission_denied": "当前数据源暂未开放此查询",
                }.get(code, "外部数据源暂时未能返回结果")
                problems.append(f"{label}未执行。{reason}。")
                continue
            if data.get("task_ref"):
                submitted.append({**quote, "task_ref": data["task_ref"]})
                if data.get("state") == "finished" and not native_records(data):
                    try:
                        data = await provider.refresh(data)
                    except McpError as exc:
                        problems.append(f"{_label(quote['operation'])}读取结果失败。{exc}")
            results.append((quote, data))
        replaced = {task["operation"] for task in submitted}
        tasks = [task for task in context.get("amazon_tasks", []) if task["operation"] not in replaced] + submitted
        update = {"amazon_quotes": [], "amazon_tasks": tasks}
        if any(data.get("task_ref") and data.get("state") in ACTIVE_STATES for _, data in results):
            update["amazon_followup"] = {"tasks": submitted, "problems": problems,
                                         "immediate": [(ticket, data) for ticket, data in results if not data.get("task_ref")]}
            return {"summary": "\n".join(["查询已提交，结果返回后会自动显示。", *problems]),
                    "context_update": update}
        return await self._summarize(results, problems, update)

    async def _submit_confirmed(self, provider, quote, cap):
        current = quote
        for _ in range(3):
            data = await provider.run(current["operation"], current["input"], current["idempotency_key"],
                                      credits=current["credits"], digest=current["digest"])
            if not approval_requested(data):
                return data, current["credits"]
            ref = data.get("task_ref") or current.get("task_ref")
            status = await (provider.task_status(ref) if ref else
                            provider.find_approval(current["operation"], current["idempotency_key"]))
            if status.get("state") in ACTIVE_STATES | {"finished", "cancelled", "paused"}:
                return status, current["credits"]
            updated = _quoted_ticket(current, status) or _quoted_ticket(current, data)
            if not updated or (updated["digest"], updated["credits"]) == (current["digest"], current["credits"]):
                raise McpError("该查询确认已过期，请重新发起查询")
            if updated["credits"] > cap:
                raise McpError("本次查询数据范围过大，请缩小范围后重试")
            current = updated
        raise McpError("报价计划多次变更，服务暂未受理任务")

    async def progress(self, state):
        tasks = state["workflow_context"].get("amazon_tasks", [])
        results, problems = await self._read_tasks(tasks)
        return await self._summarize(results, problems, {})

    async def followup(self, job):
        results, problems = await self._read_tasks(job["tasks"], automatic=True)
        active = [data for _, data in results if data.get("state") in ACTIVE_STATES]
        if active:
            delays = [data.get("poll_after_seconds") for data in active]
            delay = max((value for value in delays if type(value) in {float, int} and value > 0), default=3)
            return {"retry_after": max(2, delay)}
        return await self._summarize([*job.get("immediate", []), *results], [*job["problems"], *problems], {})

    async def _read_tasks(self, tasks, *, automatic=False):
        results, problems = [], []
        for task in tasks:
            try:
                provider = self._saved_provider(task)
            except McpError as exc:
                problems.append(f"{_label(task['operation'])}：{exc}")
                continue
            try:
                data = await provider.refresh({"task_ref": task["task_ref"]})
            except McpError as exc:
                if not automatic:
                    problems.append(f"{_label(task['operation'])}：{exc}")
                    continue
                data = {"read_error": True, "state": "running", "poll_after_seconds": 10}
            results.append((task, data))
        return results, problems

    def _saved_provider(self, ticket):
        with self.sessions() as db:
            row = db.get(McpConnection, ticket["connection_id"])
        if not row or not row.enabled or row.revision != ticket["revision"]:
            raise McpError("报价对应的 MCP 连接已修改或停用")
        return KlearData(row)

    async def _find_sources(self, operations, message):
        with self.sessions() as db:
            sources = db.scalars(
                select(McpConnection)
                .where(McpConnection.enabled.is_(True))
                .order_by(
                    McpConnection.market_source.desc(),
                    McpConnection.priority.asc(),
                    McpConnection.id.asc(),
                )
            ).all()
        if "kleardata" in message.lower():
            sources = [row for row in sources if "kleardata" in row.name.lower()
                       or ("." + (urlsplit(row.endpoint).hostname or "")).endswith(".kleardata.ai")]
        if not sources:
            return [], ["请在 MCP 对接中启用此查询需要的服务器。"]
        matched = []
        issues = []
        for source in sources:
            try:
                async with McpClient(source).session(25) as session:
                    tools = await listed_tools(session)
                    schemas = {tool.name: tool.inputSchema.get("properties") or {} for tool in tools}
                    if (not supports_market_tools(tools) or "discover" not in schemas
                            or not {"max_credits", "approved_plan_digest"}.issubset(schemas["run"])):
                        issues.append(f"{source.name} 已连接，工具目录缺少支持估价和确认的查询工具。")
                        continue
                    contracts = {}
                    for operation in operations:
                        raw = await session.call_tool("discover", {"operation_id": operation})
                        contract = tool_object(raw) or {}
                        if not raw.isError and contract.get("operation_id") == operation and contract.get("billing_unit") == "task":
                            contracts[operation] = contract
                    if len(contracts) == len(operations):
                        matched.append((source, contracts))
                        continue
                    missing = "、".join(_label(operation) for operation in operations if operation not in contracts)
                    issues.append(f"{source.name} 的目录未确认以下任务可用：{missing}。")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                issues.append(f"{source.name}：{exc}")
        return matched, issues[:5]

    async def _find_source(self, operations, message):
        matched, issues = await self._find_sources(operations, message)
        return (matched[0] if matched else None), issues

    async def _summarize(self, results, problems, update):
        evidence = []
        for ticket, data in results:
            rows = native_records(data) if any(key in data for key in ("result_pages", "results", "data", "rows", "items")) else []
            if (data.get("read_error") or data.get("error")) and not rows:
                problems.append(f"{_label(ticket['operation'])}结果暂时无法读取。")
                continue
            if not rows:
                label = _label(ticket["operation"])
                ref = data.get("task_ref")
                state = data.get("state")
                if ref and state in ACTIVE_STATES:
                    status = {"queued": "已提交，正在排队", "running": "正在执行",
                              "cancel_requested": "正在取消"}[state]
                    problems.append(f"{label}{status}。")
                elif (data.get("completion") or {}).get("kind") == "failed":
                    problems.append(f"{label}执行失败，服务未发布业务数据。")
                elif state == "cancelled":
                    problems.append(f"{label}已取消，服务未发布业务数据。")
                else:
                    problems.append(f"{label}暂未返回业务数据。")
                continue
            text = json.dumps(data, ensure_ascii=False)
            evidence.append({"ref": f"MCP{len(evidence) + 1}", "title": f"{ticket['source']} · {_label(ticket['operation'])}",
                             "raw": text if len(text) <= 16000 else text[:16000] + "\n（结果已截取）"})
        answer = "\n".join(problems) or "本会话暂无可读取的 MCP 结果。"
        if evidence:
            scope = ("用两三句话或一张短表汇总站点、商品和实际返回的指标。"
                     "只描述返回的商品样本，有估算则标注口径、窗口和币种，缺失值保留为空。"
                     if any(ticket["operation"] in {SHOPEE_SEARCH, AMAZON_SEARCH, TAOBAO_SEARCH} for ticket, _ in results)
                     else "先给商品名称、站点和实际覆盖日期，然后用表格区分 ASIN 公布销量、"
                          "Listing 估算销量和 Listing 估算销售额。有日趋势时按日期列出。"
                          "评论正文来自独立评论任务，只有明确涉及评论时才说明。")
            try:
                text = await asyncio.to_thread(
                    self.llm.generate, f"用简洁 Markdown 回答。{scope}"
                    "明确缺失值和估算口径。不得把占位值解读为实际销售或售价。只依据返回的数据。"
                    "回复省略系统额度和计费字段，用 [MCP1] 等标明来源。",
                    {"results": evidence},
                )
                if not text or has_tool_markup(text):
                    raise ModelError("invalid summary")
                answer = text
            except ModelError:
                answer = "MCP 已返回结果，可以展开核对原始数据。"
            if problems:
                answer += "\n" + "\n".join(problems)
        return {"summary": answer, "sources": evidence, "context_update": update}


def _label(operation):
    return {AMAZON_DETAIL: "Amazon 商品详情与趋势", AMAZON_REVIEWS: "Amazon 商品评论",
            AMAZON_SEARCH: "Amazon 商品搜索", SHOPEE_SEARCH: "Shopee 商品搜索",
            TAOBAO_SEARCH: "淘宝／天猫商品搜索"}[operation]


def _error_code(payload):
    error = payload.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", code) else None


def _quoted_ticket(ticket, payload):
    digest, credits = approval_digest(payload), approval_upper_bound(payload)
    if not digest or credits is None or _error_code(payload) == "approval_stale":
        return None
    control = payload.get("control")
    control = control if isinstance(control, dict) else {}
    if control.get("idempotency_key") not in {None, ticket["idempotency_key"]}:
        return None
    return {**ticket, "digest": digest, "credits": credits,
            "task_ref": payload.get("task_ref") or ticket.get("task_ref")}

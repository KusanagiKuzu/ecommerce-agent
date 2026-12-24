"""聊天回放只读原记录，按当前成员、工具规则和调查归属重新检查。"""
from datetime import UTC
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.db.models import BusinessPlan, Investigation, User
from app.services.tool_policy import Turn, descriptor, digest, evaluate

HIDDEN = "历史证据的范围或权限无法核实，已隐藏原回答。请核对授权后重新查询。"
HISTORY = "历史记录（未重新查询）"
_PLAN_TOOLS = {"广告调查计划", "经营汇报", "经营任务中心", "经营异常提醒", "重查单品经营日报"}


def protected(row):
    if row.role != "assistant":
        return False
    if row.content.startswith(("本轮新查本地经营日报", "复查快照 ", "广告调查 #", "广告调查有 ")):
        return True
    for source in row.sources or []:
        if isinstance(source, dict) and (
            "jd_report" in source or "order_case_id" in source or "finance_scope" in source or "plan_scope" in source
            or str(source.get("title", "")).endswith(("query_finance", "query_profit"))
        ):
            return True
    return any(e.get("tool") in _PLAN_TOOLS
               or str(e.get("tool", "")).endswith(("query_finance", "query_profit"))
               for e in (row.metadata_json or {}).get("trace", []) if isinstance(e, dict))


def model_history(rows, limit):
    # 不允许后续模型从原文推断最新状态，范围由服务端单独传递。
    return [{"role": row.role, "content": HISTORY if protected(row) else row.content[:limit]}
            for row in rows]


def case_matches(plan, case):
    return (case is not None and all(plan.get(k) == getattr(case, k) for k in ("store", "platform", "sku"))
            and plan.get("date") == case.date.isoformat())


class ReplayAccess:
    def __init__(self, db, username):
        self.db = db
        self.username = username
        self.stores = None
        self.cases = {}

    def allowed(self, row):
        return self.check_sources(row.conversation_id, row.sources)

    def check_sources(self, conversation_id, sources):
        from app.routes.investigations import allowed_stores

        if self.stores is None:
            self.user = self.db.scalar(select(User).filter_by(username=self.username, is_active=True))
            self.stores = allowed_stores(self.db, self.user) if self.user else {}
        turn = Turn(None, self.username, conversation_id)
        found = False
        for src in sources or []:
            if not isinstance(src, dict):
                return False
            scope = src.get("finance_scope") or src.get("plan_scope") or src.get("history_scope")
            if not isinstance(scope, dict) or not scope:
                if "finance_scope" in src or "plan_scope" in src:
                    return False
                continue
            found = True
            store = scope.get("store")
            if not store or store not in self.stores or self.stores[store] != scope.get("platform"):
                return False
            tool = src.get("evidence_tool", "query_finance")
            args = src.get("evidence_args") or dict(
                store=store, sku=scope.get("sku"), platform=scope["platform"],
                start_date=scope.get("start"), end_date=scope.get("end"))
            decision = evaluate(self.db, turn, descriptor(None, tool, args), digest(args))
            if decision == "deny" or (("jd_report" in src or "order_case_id" in src) and decision != "allow"):
                return False
            if "order_case_id" in src:
                case = self.db.get(Investigation, src["order_case_id"])
                if (not case or case.owner != self.username or case.alert_type != "orders_drop"
                        or case.date.isoformat() != scope.get("case_day", scope.get("end"))
                        or any(scope.get(k) != getattr(case, k) for k in ("store", "platform", "sku"))):
                    return False
                if "experience_ref" in src:
                    if not self.db.info.get("jd_simulation"):
                        return False
                    from app.services.jd_experience import current
                    from app.services.simulated_prices import read
                    item = current(self.db, case, read(self.db, case.id), self.username)
                    if not item or src["experience_ref"] != [case.id, item["version"], item["revision"]]:
                        return False
                if "jd_links" in src:
                    from app.services.jd_market import linked, watch_matches
                    from app.db.models import Watch, WatchSnapshot
                    if not self.db.info.get("jd_simulation"):
                        return False
                    valid = {(r.watch_id, r.product_id) for r in linked(self.db, case)}
                    for wid, pid in src["jd_links"]:
                        if (wid, pid) not in valid or not watch_matches(self.db.get(Watch, wid), pid):
                            return False
                    for wid, sid in src.get("jd_snapshots", []):
                        snapshot = self.db.get(WatchSnapshot, sid)
                        if not snapshot or snapshot.watch_id != wid or not any(
                                pair[0] == wid for pair in src["jd_links"]):
                            return False
            case_id = src.get("case_id")
            if case_id:
                if case_id not in self.cases:
                    self.cases[case_id] = self.db.execute(
                        select(BusinessPlan, Investigation).join(Investigation).filter(
                            BusinessPlan.case_id == case_id, BusinessPlan.owner_id == self.user.id,
                            BusinessPlan.owner == self.username)
                    ).first()
                pair = self.cases[case_id]
                if (not pair or not case_matches(pair[0].scope, pair[1])
                        or any(scope.get(k) != getattr(pair[1], k) for k in ("store", "platform", "sku"))):
                    return False
                read = {"case_id": case_id}
                if evaluate(self.db, turn, descriptor(None, "read_plan", read), digest(read)) == "deny":
                    return False
        return found

    def content(self, row, *, replay=False):
        if not protected(row):
            return row.content
        if not self.allowed(row):
            return HIDDEN
        if row.content.startswith(HISTORY):
            return row.content
        # 页面在每轮结束后也会加载历史。只有主动回放才声明这次未查询。
        when = row.created_at.replace(tzinfo=UTC).astimezone(ZoneInfo("Asia/Shanghai"))
        stamp = f"记录时间（北京时间）{when:%Y-%m-%d %H:%M:%S}"
        prefix = f"{HISTORY} · {stamp}" if replay else stamp
        return prefix + "\n\n" + row.content.replace("本轮新查本地经营日报", "本地经营日报")

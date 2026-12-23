"""自动化任务调度器 —— 融合原版任务状态机（启用/停用/立即执行/计划管理）与北京时间日报生成及 MCP 关注商品自动采集。"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, time, timedelta
from enum import Enum
from hashlib import sha256
from typing import Any, Callable

from sqlalchemy import func, select, update

from app.agents.llm import ModelError
from app.db.models import (
    DailyReport,
    McpConnection,
    StoreDaily,
    Watch,
    WatchPoll,
    WatchProviderTask,
    WatchSnapshot,
    utc_now,
)
from app.db.session import begin_immediate
from app.integrations.kleardata import (
    DETAIL_OPERATIONS,
    MCP_QUERY_CREDIT_LIMIT,
    KlearData,
    _summarize_exception,
    approval_requested,
    credit_exhausted,
    is_failover_error,
    run_detail_with_escalation,
    run_with_failover,
)
from app.integrations.mcp_client import McpError
from app.services.competitors import SHANGHAI, detail_snapshot
from app.services.daily_analysis import diagnose_daily_report, run_daily_analysis

logger = logging.getLogger(__name__)


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    DISABLED = "disabled"


class TaskType(str, Enum):
    DAILY_ANALYSIS = "daily_analysis"
    COMPETITOR_MONITOR = "competitor_monitor"


class AutomationTask:
    """可检视、可调度的后台自动化任务对象（原版 electric 逻辑）。"""

    def __init__(
        self,
        task_id: str,
        name: str,
        task_type: TaskType,
        schedule_time: time,
        enabled: bool = True,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.task_id = task_id
        self.name = name
        self.task_type = task_type
        self.schedule_time = schedule_time
        self.enabled = enabled
        self.config = config or {}
        self.status = TaskStatus.PENDING if enabled else TaskStatus.DISABLED
        self.last_run: datetime | None = None
        self.next_run: datetime | None = None
        self.last_result: dict[str, Any] | None = None
        self.run_count = 0
        self.error_count = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "name": self.name,
            "task_type": self.task_type.value,
            "schedule_time": self.schedule_time.strftime("%H:%M"),
            "enabled": self.enabled,
            "config": self.config,
            "status": self.status.value,
            "last_run": self.last_run.isoformat() if self.last_run else None,
            "next_run": self.next_run.isoformat() if self.next_run else None,
            "last_result": self.last_result,
            "run_count": self.run_count,
            "error_count": self.error_count,
        }


class AutomationScheduler:
    """统一自动化调度器：按北京时间执行每日经营日报分析与外部关注商品快照轮询，同时支持手动控制。"""

    def __init__(self, sessions, settings, operations_agent=None) -> None:
        self.sessions = sessions
        self.engine = sessions.kw["bind"]
        self.settings = settings
        self.operations_agent = operations_agent
        self.before_daily: Callable | None = None
        self.after_daily: Callable | None = None
        self.competitor_day = None
        self.detail_capabilities: dict[tuple[int, str], bool] = {}
        self.tasks: dict[str, AutomationTask] = {}
        self.handlers: dict[TaskType, Callable] = {
            TaskType.DAILY_ANALYSIS: self._handle_daily_task,
            TaskType.COMPETITOR_MONITOR: self._handle_competitor_task,
        }
        self._init_default_tasks()

    def _init_default_tasks(self) -> None:
        daily_time = time(self.settings.daily_hour, 0)
        enabled = bool(self.settings.scheduler_enabled)
        self.add_task(
            AutomationTask(
                task_id="daily_analysis",
                name="每日经营日报与异常诊断",
                task_type=TaskType.DAILY_ANALYSIS,
                schedule_time=daily_time,
                enabled=enabled,
                config={"timezone": "Asia/Shanghai"},
            )
        )
        self.add_task(
            AutomationTask(
                task_id="competitor_monitor",
                name="关注商品每日快照采集",
                task_type=TaskType.COMPETITOR_MONITOR,
                schedule_time=daily_time,
                enabled=enabled,
                config={"timezone": "Asia/Shanghai"},
            )
        )

    def add_task(self, task: AutomationTask) -> None:
        self.tasks[task.task_id] = task
        self._update_next_run(task)

    def get_task(self, task_id: str) -> AutomationTask | None:
        return self.tasks.get(task_id)

    def get_all_tasks(self) -> list[dict[str, Any]]:
        return [task.to_dict() for task in self.tasks.values()]

    def enable_task(self, task_id: str) -> None:
        if task_id in self.tasks:
            self.tasks[task_id].enabled = True
            self.tasks[task_id].status = TaskStatus.PENDING
            self._update_next_run(self.tasks[task_id])

    def disable_task(self, task_id: str) -> None:
        if task_id in self.tasks:
            self.tasks[task_id].enabled = False
            self.tasks[task_id].status = TaskStatus.DISABLED

    def _update_next_run(self, task: AutomationTask) -> None:
        now = datetime.now(SHANGHAI)
        scheduled = datetime.combine(now.date(), task.schedule_time, tzinfo=SHANGHAI)
        if scheduled <= now:
            scheduled = scheduled + timedelta(days=1)
        task.next_run = scheduled

    async def trigger_task(self, task_id: str) -> dict[str, Any]:
        task = self.get_task(task_id)
        if task is None:
            raise LookupError("任务不存在")
        task.status = TaskStatus.RUNNING
        task.last_run = datetime.now(SHANGHAI)
        try:
            handler = self.handlers[task.task_type]
            result = await handler(task.config)
            task.status = TaskStatus.SUCCESS
            task.last_result = result
            task.run_count += 1
            return {"success": True, "result": result}
        except Exception as exc:
            task.status = TaskStatus.FAILED
            task.last_result = {"error": str(exc)}
            task.error_count += 1
            return {"success": False, "error": str(exc)}
        finally:
            self._update_next_run(task)

    async def _handle_daily_task(self, _config: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(SHANGHAI)
        day = now.date()
        daily = None
        with self.sessions.begin() as db:
            begin_immediate(db)
            latest = db.scalar(select(func.max(StoreDaily.day)).where(StoreDaily.day <= day))
            if latest and not db.get(DailyReport, latest):
                daily = run_daily_analysis(db, latest)
        if daily and daily["alerts"] and self.operations_agent:
            try:
                await asyncio.to_thread(self._diagnose_daily, latest, daily)
            except ModelError as exc:
                logger.warning("日报 Agent 诊断失败：%s", exc)
        return {
            "latest_day": latest.isoformat() if latest else None,
            "generated": daily is not None,
        }

    async def _handle_competitor_task(self, _config: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(SHANGHAI)
        summary = await self._poll_day_watches(now.date())
        if summary["failed"] > 0 and summary["succeeded"] == 0 and summary["pending"] == 0:
            raise RuntimeError(
                f"关注商品定时采集全部失败（共 {summary['failed']} 个商品采集异常）"
            )
        return {"day": now.date().isoformat(), "polled": True, **summary}

    async def run(self) -> None:
        while True:
            try:
                await self.tick(datetime.now(SHANGHAI))
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("定时运营任务失败")
            await asyncio.sleep(300)

    async def tick(self, now: datetime) -> None:
        if now.hour < self.settings.daily_hour:
            return
        if self.before_daily:
            await asyncio.to_thread(self.before_daily, now)
        day = now.date()
        daily = None
        daily_task = self.tasks.get("daily_analysis")
        comp_task = self.tasks.get("competitor_monitor")

        with self.sessions.begin() as db:
            begin_immediate(db)
            latest = None
            if daily_task is None or daily_task.enabled:
                latest = db.scalar(select(func.max(StoreDaily.day)).where(StoreDaily.day < day))
                if latest and not db.get(DailyReport, latest):
                    daily = run_daily_analysis(db, latest)
            pending = (
                Watch.active.is_(True),
                Watch.id.not_in(
                    select(WatchPoll.watch_id).where(
                        WatchPoll.day == day, WatchPoll.done.is_(True)
                    )
                ),
            )
            work = (
                db.scalars(select(Watch).where(*pending).order_by(Watch.id)).all()
                if (comp_task is None or comp_task.enabled)
                else []
            )
            sources = (
                db.scalars(
                    select(McpConnection)
                    .where(McpConnection.enabled.is_(True))
                    .order_by(
                        McpConnection.market_source.desc(),
                        McpConnection.priority,
                        McpConnection.id,
                    )
                ).all()
                if work
                else []
            )

        if self.after_daily and latest:
            await asyncio.to_thread(self.after_daily, latest)
        if daily is not None:
            if daily_task:
                daily_task.last_run = now
                daily_task.status = TaskStatus.SUCCESS
                daily_task.run_count += 1
                daily_task.last_result = {"day": latest.isoformat(), "alerts": len(daily["alerts"])}
            if daily["alerts"] and self.operations_agent:
                try:
                    await asyncio.to_thread(self._diagnose_daily, latest, daily)
                except ModelError as exc:
                    logger.warning("日报 Agent 诊断失败：%s", exc)

        if not sources:
            return

        if self.competitor_day != day:
            self.detail_capabilities.clear()
            self.competitor_day = day

        problem = "已启用的 MCP 中暂无已适配的商品详情工具"
        compatible_providers: list[KlearData] = []
        for source in sources:
            key = (source.id, source.revision)
            provider = KlearData(source)
            try:
                if key not in self.detail_capabilities:
                    self.detail_capabilities[key] = await provider.supports_detail_requests()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                problem = str(exc) or type(exc).__name__
                logger.warning("检测 MCP 连接 id=%s 详情能力失败，已跳过：%s", source.id, problem)
                continue
            if self.detail_capabilities[key]:
                compatible_providers.append(provider)

        if compatible_providers:
            summary = await self.poll_watches(day, compatible_providers, work)
            if comp_task:
                comp_task.last_run = now
                if summary["failed"] > 0 and summary["succeeded"] == 0 and summary["pending"] == 0:
                    comp_task.status = TaskStatus.FAILED
                    comp_task.error_count += 1
                else:
                    comp_task.status = TaskStatus.SUCCESS
                    comp_task.run_count += 1
                comp_task.last_result = {"day": day.isoformat(), "watches": len(work), **summary}
            return

        with self.sessions.begin() as db:
            db.execute(update(Watch).where(*pending).values(last_error=problem))

    async def _poll_day_watches(self, day) -> dict[str, int]:
        pending = (
            Watch.active.is_(True),
            Watch.id.not_in(
                select(WatchPoll.watch_id).where(
                    WatchPoll.day == day, WatchPoll.done.is_(True)
                )
            ),
        )
        with self.sessions() as db:
            work = db.scalars(select(Watch).where(*pending).order_by(Watch.id)).all()
            sources = (
                db.scalars(
                    select(McpConnection)
                    .where(McpConnection.enabled.is_(True))
                    .order_by(
                        McpConnection.market_source.desc(),
                        McpConnection.priority,
                        McpConnection.id,
                    )
                ).all()
                if work
                else []
            )
        compatible_providers: list[KlearData] = []
        problem = "已启用的 MCP 中暂无已适配的商品详情工具"
        for source in sources:
            provider = KlearData(source)
            try:
                if await provider.supports_detail_requests():
                    compatible_providers.append(provider)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                problem = str(exc) or type(exc).__name__
                logger.warning("检测 MCP 连接 id=%s 详情能力失败，已跳过：%s", source.id, problem)
                continue
        if compatible_providers:
            return await self.poll_watches(day, compatible_providers, work)
        if work:
            with self.sessions.begin() as db:
                db.execute(update(Watch).where(*pending).values(last_error=problem[:500]))
            return {"total": len(work), "succeeded": 0, "pending": 0, "failed": len(work), "skipped": 0}
        return {"total": 0, "succeeded": 0, "pending": 0, "failed": 0, "skipped": 0}

    def _diagnose_daily(self, day, report) -> None:
        with self.sessions() as db:
            diagnose_daily_report(db, day, report, self.operations_agent)

    async def poll_watches(self, day, provider, work) -> dict[str, int]:
        providers = provider if isinstance(provider, list) else [provider]
        summary = {"total": len(work), "succeeded": 0, "pending": 0, "failed": 0, "skipped": 0}
        if not providers:
            return summary
        # 本日已有额度不足回执时，重启或下一次轮询也不能换源继续。
        with self.sessions() as db:
            saved = db.scalars(select(WatchProviderTask.result).where(WatchProviderTask.day == day))
            if any(credit_exhausted(result) for result in saved):
                return {**summary, "skipped": len(work)}
        for watch in work:
            claim = utc_now()
            with self.sessions.begin() as db:
                begin_immediate(db)
                live_providers = []
                for p in providers:
                    source = db.get(McpConnection, p.reference["id"])
                    if source is not None and source.enabled and source.revision == p.reference["revision"]:
                        live_providers.append(p)
                if not live_providers:
                    return summary
                primary = live_providers[0]
                poll = db.get(WatchPoll, (day, watch.id))
                current = db.get(Watch, watch.id)
                if not current or not current.active:
                    summary["skipped"] += 1
                    continue
                if poll is None:
                    poll = WatchPoll(day=day, watch_id=watch.id)
                    db.add(poll)
                    db.flush()
                if poll.done:
                    summary["skipped"] += 1
                    continue
                if poll.claimed_at and claim - poll.claimed_at < timedelta(minutes=2):
                    summary["skipped"] += 1
                    continue
                task = db.get(WatchProviderTask, (day, watch.id))
                if task is None:
                    task = WatchProviderTask(
                        day=day,
                        watch_id=watch.id,
                        connection=primary.reference,
                        result={},
                    )
                    db.add(task)
                elif is_failover_error(task.result) or task.connection not in [
                    p.reference for p in live_providers
                ]:
                    # 若上次失败或原连接已停用/变更，允许重置并顺延当前可用连接重试
                    task.connection = primary.reference
                    task.result = {}
                payload = task.result
                bound_ref = task.connection
                poll.claimed_at = claim

            active_provider = next(
                (p for p in live_providers if p.reference == bound_ref), primary
            )
            key = sha256(
                f"{self.engine.url.database}:{active_provider.reference}:watch:{watch.platform}:{watch.product_id}:{day}".encode()
            ).hexdigest()
            pending = False
            try:
                if not payload:
                    active_provider, payload, _used_op = await run_detail_with_escalation(
                        live_providers,
                        watch.platform,
                        watch.product_id,
                        key,
                        poll_attempts=2,
                        poll_interval=2.0,
                    )
                elif payload.get("task_ref"):
                    try:
                        payload = await active_provider.refresh(payload)
                        if (
                            not credit_exhausted(payload) and payload.get("state") == "finished"
                            and "result_pages" not in payload
                            and "results" not in payload
                        ):
                            payload = await active_provider.refresh(payload)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        code = getattr(exc, "error_code", None) or "mcp_error"
                        payload = {"error": {"code": code, "message": str(exc) or type(exc).__name__}}
                    # 若原异步任务失败或完成但无有效商品字段，自动顺延其余连接重试
                    refreshed_pending = payload.get("state") in {"queued", "running", "cancel_requested"}
                    refreshed_fields = (
                        detail_snapshot(payload)
                        if not refreshed_pending and not is_failover_error(payload) and not approval_requested(payload)
                        else {}
                    )
                    if not refreshed_pending and not refreshed_fields and not credit_exhausted(payload):
                        backups = [p for p in live_providers if p.reference != active_provider.reference]
                        if backups:
                            active_provider, payload, _used_op = await run_detail_with_escalation(
                                backups,
                                watch.platform,
                                watch.product_id,
                                sha256(f"{key}:failover".encode()).hexdigest(),
                                poll_attempts=2,
                                poll_interval=2.0,
                            )
                error = payload.get("error") or payload.get("read_error")
                pending = payload.get("state") in {"queued", "running", "cancel_requested"}
                approval_required = approval_requested(payload)
                fields = (
                    detail_snapshot(payload)
                    if not pending and not approval_required
                    else {}
                )
                if fields:
                    error = None
                if approval_required:
                    problem = "MCP 需要额外授权后才能采集"
                elif isinstance(error, dict):
                    if credit_exhausted(payload):
                        problem = "外部数据源可用额度不足，已停止本批采集，请核实额度"
                    else:
                        problem = error.get("message") or error.get("code")
                elif error:
                    problem = "市场数据 MCP 返回错误"
                elif pending:
                    problem = "MCP 正在采集，下次定时检查时续查"
                else:
                    problem = None
                failed_result = bool(error) or is_failover_error(payload)
                done = bool(fields) or credit_exhausted(payload) or approval_required or (
                    not pending and not failed_result and not payload.get("read_error")
                )
            except asyncio.CancelledError:
                with self.sessions.begin() as db:
                    begin_immediate(db)
                    poll = db.get(WatchPoll, (day, watch.id))
                    if poll and poll.claimed_at == claim:
                        poll.claimed_at = None
                raise
            except Exception as exc:
                if isinstance(exc, McpError) and credit_exhausted({"error": {"code": exc.error_code}}):
                    payload = {"error": {"code": exc.error_code}}
                err_text = _summarize_exception(exc)
                logger.warning(
                    "关注商品 %s/%s (watch_id=%s) 定时采集异常，已记录错误并继续采集其余商品：%s",
                    watch.platform,
                    watch.product_id,
                    watch.id,
                    err_text,
                )
                fields, problem, done, pending = {}, err_text, False, False

            if fields:
                summary["succeeded"] += 1
            elif pending:
                summary["pending"] += 1
            else:
                summary["failed"] += 1

            with self.sessions.begin() as db:
                begin_immediate(db)
                poll = db.get(WatchPoll, (day, watch.id))
                row = db.get(Watch, watch.id)
                if not poll or not row or poll.claimed_at != claim:
                    continue
                task = db.get(WatchProviderTask, (day, watch.id))
                task.connection = active_provider.reference
                task.result = payload
                row.last_error = (
                    None if fields else str(problem or "服务未提供可保存的商品字段")[:500]
                )
                if fields:
                    db.add(
                        WatchSnapshot(
                            watch_id=watch.id,
                            source="mcp",
                            source_ref=key,
                            data=fields,
                            raw=payload,
                        )
                    )
                poll.claimed_at = None
                poll.done = done
            if credit_exhausted(payload):
                summary["skipped"] = summary["total"] - sum(summary[k] for k in ("succeeded", "failed", "pending"))
                break
        return summary

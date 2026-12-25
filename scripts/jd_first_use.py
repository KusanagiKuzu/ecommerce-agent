"""阶段 7 本机测试，默认离线。每个样本独立容器，仅按指定日期日结。"""
import argparse
import os
import re
import sys
from datetime import date, timedelta

from sqlalchemy import select

from jd_site import ROOT, configure_site, load_candidates

ORIGIN = date(2026, 12, 24)
STATIC = ROOT / "local-evaluations" / "p2-static"


def local_only(event, args):
    if event == "socket.connect":
        address = args[1]
        from jd_limited_ai import NETWORK
        if NETWORK.get() and isinstance(address, tuple) and address[1] == 443:
            return
        if not isinstance(address, tuple) or address[0] not in ("127.0.0.1", "::1"):
            raise PermissionError("离线样本禁止外部连接")


def application():
    os.environ.update(SCHEDULER_ENABLED="0", LLM_PROVIDER="missing", DEEPSEEK_API_KEY=" ",
                      REDIS_URL=" ", HF_HUB_OFFLINE="1", RAG_EMBEDDING_MODEL=" ",
                      INVESTIGATIONS_ENABLED="1", AD_REPORTS_ENABLED="1", ADMIN_USERNAME="admin")
    if not (STATIC / "dist/index.html").is_file():
        raise RuntimeError("请先构建独立前端 p2-static/dist")
    import app.main as main
    from app.db.models import McpConnection
    from app.services import order_investigations  # 注册模拟调查与竞品表
    from app.services.simulated_store import metadata
    main.STATIC_DIR = STATIC
    main.FRONTEND_DIST_DIR = STATIC / "dist"
    app = main.create_app()
    sessions = app.state.sessions
    sessions.configure(info={"jd_simulation": True})
    with sessions() as db:
        if db.scalar(select(McpConnection.id).where(McpConnection.enabled)):
            raise RuntimeError("离线样本不可启用外部连接")
    metadata.create_all(sessions.kw["bind"])
    return app


def close_days(sessions, offset, *, fresh=False):
    from app.db.models import DailyReport, StoreMembership, User
    from app.services.daily_analysis import run_daily_analysis
    from app.services.order_investigations import open_alerts
    from app.services.simulated_store import STORE, advance, clock
    with sessions() as db:
        last = db.scalar(select(clock.c.through))
    if fresh:
        if last or load_candidates(sessions) != 3:
            raise RuntimeError("非空样本或缺少本机历史候选，停止初始化")
        with sessions.begin() as db:
            db.add(StoreMembership(user_id=db.scalar(select(User.id).filter_by(username="admin")),
                                   store=STORE, platform="jd"))
    elif not last:
        raise RuntimeError("未找到原样本经营日")
    # 从最近一天复核中断的日结，已有报告和同日通知不会重复创建。
    for n in range((last - ORIGIN).days if last else 0, offset + 1):
        target = ORIGIN + timedelta(days=n)
        last = advance(sessions, target, mode="accelerated", origin=ORIGIN)
        if last != target:
            break
        with sessions.begin() as db:
            if not db.get(DailyReport, last):
                run_daily_analysis(db, last)
        open_alerts(sessions, last)
    return last


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample")
    parser.add_argument("--monitor", action="store_true", help="每三秒核对本机匿名计数，仅追加变化")
    parser.add_argument("--check", action="store_true", help="核对样本后退出，不启动网页")
    parser.add_argument("mode", choices=["new", "resume"])
    parser.add_argument("--through", type=int, choices=range(5), default=0)
    parser.add_argument("--ai-calls", type=int, choices=range(1, 11), help="已批准的本场分类调用上限")
    parser.add_argument("--consent", action="store_true", help="参与者同意发送短句且费用已核对")
    args = parser.parse_args()
    key = None
    if args.ai_calls:
        if args.mode != "resume" or args.check or not args.consent:
            parser.error("仅在已有独立样本、费用确认和参与者知情后启用")
        from app.env import Settings
        settings = Settings.from_env()
        if settings.deepseek_url.rstrip("/") != "https://api.deepseek.com" or not settings.deepseek_key:
            parser.error("需配置官方 DeepSeek")
        key = settings.deepseek_key
        del settings
    if not re.fullmatch(r"[a-z][a-z0-9]{1,15}", args.sample) or (args.mode == "new" and args.through):
        parser.error("样本用 2–16 位小写字母数字，首位字母，新样本从第 0 日开始")
    label = "jd-p2-" + args.sample
    home = ROOT / "local-evaluations" / label
    if args.mode == "new":
        home.mkdir(exist_ok=False)
    elif not (home / "keys.json").is_file():
        parser.error("缺少原样本，禁止替换")
    configure_site(home, "aura-" + label, label, resume=args.mode == "resume")
    from jd_limited_ai import LimitedRouter
    sys.addaudithook(local_only)
    import uvicorn
    from sqlalchemy import text
    app = application()
    sessions = app.state.sessions
    with sessions.kw["bind"].connect() as lock:
        if not lock.scalar(text("SELECT pg_try_advisory_lock(71224)")):
            raise RuntimeError("此样本已有服务，请先结束该样本的进程")
        day = close_days(sessions, args.through, fresh=args.mode == "new")
        if key:
            app.state.chat.jd_router = LimitedRouter(home, args.ai_calls, key)
            app.state.jd_limited_ai = True
        mode = "DeepSeek 限次分类" if key else "离线"
        print(f"{label} {mode}模拟截至 {day}，入口 /assistant", flush=True)
        if args.check:
            from app.services.order_investigations import trial_tasks
            with sessions() as db:
                tasks = trial_tasks(db, "admin")
                if not tasks or not all(t["report"] and t["conversation"] for t in tasks):
                    raise RuntimeError("无法找回经营汇报与调查")
                print("调查数", len(tasks), "方案数", sum(len(t["versions"]) for t in tasks))
            if args.monitor:
                from jd_observer import snapshot
                print(snapshot(sessions, home))
            return
        from contextlib import nullcontext
        from jd_observer import observe
        with observe(sessions, home) if args.monitor else nullcontext():
            uvicorn.run(app, host="127.0.0.1", port=0, access_log=False)


if __name__ == "__main__":
    main()

"""独立持久化京东开发站，默认关闭外部模型，容器仅监听本机。"""
import json
import os
import secrets
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from subprocess import check_output

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
HOME = ROOT / "local-evaluations" / "jd-sim-v1"
NAME = "aura-jd-sim-v1"


def docker(*args, **kwargs):
    return check_output(["docker", *args], text=True, timeout=45, **kwargs).strip()


def configure(live=False):
    return configure_site(HOME, NAME, "jd-sim-v1", live=live)


def configure_site(home, name, label, *, live=False, resume=False):
    home.mkdir(parents=True, exist_ok=True)
    secret = home / "keys.json"
    found = docker("ps", "-aq", "--filter", f"name=^/{name}$")
    if resume and not found:
        raise RuntimeError("原容器缺失，不重建样本")
    if not secret.exists():
        if found:
            raise RuntimeError("本机密钥缺失，不接管已有容器")
        with secret.open("x") as file:
            json.dump([secrets.token_hex(32) for _ in range(3)], file)
    password, admin, jwt = json.loads(secret.read_text())
    if not found:
        docker("run", "--pull=never", "--name", name, "--label", f"aura.site={label}",
               "-d", "-p", "127.0.0.1::5432", "-e", "POSTGRES_PASSWORD",
               "-e", "POSTGRES_DB=jd_sim", "postgres:16-alpine",
               env=dict(os.environ, POSTGRES_PASSWORD=password))
    info = json.loads(docker("inspect", name))[0]
    if info["Config"]["Labels"].get("aura.site") != label:
        raise RuntimeError("非模拟站容器")
    if not info["State"]["Running"]:
        docker("start", name)
    host, port = docker("port", name, "5432/tcp").split(":")
    if host != "127.0.0.1" or int(port) == 5432:
        raise RuntimeError("模拟库端口不安全")
    for _ in range(60):
        try:
            with psycopg.connect(host=host, port=port, user="postgres", dbname="jd_sim",
                                 password=password, connect_timeout=2):
                break
        except psycopg.OperationalError:
            time.sleep(.5)
    else:
        raise RuntimeError("模拟库未就绪")
    os.environ.update(DATABASE_URL=f"postgresql+psycopg://postgres:{password}@{host}:{port}/jd_sim",
                      ADMIN_USERNAME="admin", ADMIN_DEFAULT_PASSWORD=admin, JWT_SECRET=jwt,
                      SCHEDULER_ENABLED="1", DAILY_REPORT_HOUR="0", REDIS_URL=" ",
                      RAG_EMBEDDING_MODEL=" ", HF_HUB_OFFLINE="1", INVESTIGATIONS_ENABLED="1",
                      AD_REPORTS_ENABLED="1", LLM_PROVIDER="deepseek" if live else "missing")
    if not live:
        os.environ["DEEPSEEK_API_KEY"] = " "
    return admin


def load_candidates(sessions):
    from datetime import date
    from app.services.jd_market import import_receipt
    path = HOME / "cups500.json"
    if not path.exists():
        return 0
    if not sessions.kw.get("info", {}).get("jd_simulation"):
        raise RuntimeError("仅允许在隔离模拟库导入历史候选")
    with sessions.begin() as db:
        count = import_receipt(db, json.loads(path.read_text(encoding="utf8")), date(2026, 12, 24))
        load_attempts(db)
        return count


def load_attempts(db):
    """仅配对这批本机单件请求与终态回执，不恢复网络调用。"""
    from app.integrations.kleardata import DETAIL_OPERATIONS, terminal_detail_error
    from app.services.jd_detail import stale_receipt
    from app.services.jd_market import candidates, record_attempt
    from app.services.competitors import SHANGHAI
    from sqlalchemy import select

    def read(name):
        return json.loads((HOME / name).read_text(encoding="utf8"))

    for stem, color in (("white500", "白色"), ("navy500", "藏蓝色")):
        if not (HOME / (stem + "-result.json")).exists():
            continue
        result = read(stem + "-result.json")
        original = read("white500-request.json" if stem == "white500" else "navy500.sent")
        pid = original["input"]["item_id"]
        title = db.scalar(select(candidates.c.title).filter_by(product_id=pid))
        if not title or color not in title or original["operation"] != DETAIL_OPERATIONS["jd"]:
            continue
        if stem == "white500":
            quote = read("white500-quote.json")
            if original["idempotency_key"] != quote["control"]["idempotency_key"]:
                continue
            stale_receipt(quote, result)
            reason = "approval_stale"
        else:
            if (not terminal_detail_error(result) or result["progress"].get("result_items") != 0
                    or len(result["steps"]) != 1 or result["steps"][0].get("reason_code") != "collection_failed"
                    or result["billing"].get("settled_credits") != 0
                    or result["billing"].get("reserved_credits") != 0):
                continue
            reason = "collection_failed"
        record_attempt(db, pid, datetime.fromisoformat(result["created_at"]).astimezone(SHANGHAI).date(), reason)


def prepare(app):
    from sqlalchemy import select
    from app.db.models import DailyReport, McpConnection, StoreMembership, User
    from app.db.session import dialect_insert
    from app.services.daily_analysis import run_daily_analysis
    from app.services.order_investigations import open_alerts
    from app.services.competitors import SHANGHAI
    from app.services.simulated_store import STORE, advance, metadata
    sessions = app.state.sessions
    with sessions() as db:
        if db.scalar(select(McpConnection.id).where(McpConnection.enabled)):
            raise RuntimeError("隔离站不接受已启用的外部连接")
    metadata.create_all(sessions.kw["bind"])
    sessions.configure(info={"jd_simulation": True})
    load_candidates(sessions)
    scheduler = app.state.scheduler
    scheduler.operations_agent = None
    scheduler.tasks["competitor_monitor"].enabled = False
    scheduler.before_daily = lambda now: advance(sessions, now.date() - timedelta(days=1))
    scheduler.after_daily = lambda day: open_alerts(sessions, day)
    day = scheduler.before_daily(datetime.now(SHANGHAI))
    with sessions.begin() as db:
        report = db.get(DailyReport, day)
        # 首次初始化或从未启用订单规则的模拟站迁移。后续撤销成员不自动补回。
        legacy = report and not any("order_comparison" in m for m in report.data.get("metrics", []))
        if not db.scalar(select(DailyReport.day)) or legacy:
            uid = db.scalar(select(User.id).filter_by(username="admin"))
            db.execute(dialect_insert(db, StoreMembership).values(
                store=STORE, user_id=uid, platform="jd").on_conflict_do_nothing())
        if legacy:
            run_daily_analysis(db, day)
    return day


if __name__ == "__main__":
    configure()
    import uvicorn
    from app.main import app
    prepare(app)
    uvicorn.run(app, host="127.0.0.1", port=18770)

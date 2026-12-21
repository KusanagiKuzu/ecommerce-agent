"""仅本机人工体验。临时 SQLite 模拟店铺，规划和解读使用真实 DeepSeek。"""
import asyncio
import os
import secrets
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

import uvicorn


def seed(sessions):
    from app.db.models import EvidenceSnapshot, Investigation, StoreDaily, utc_now
    from app.services import business_plans as plans
    from tests import test_business_plans as sample

    sample.NOW = datetime(2026, 12, 8, 8)
    with sessions.begin() as db:
        sample.seed(db)
    sample.DurableTests.add_campaign(SimpleNamespace(sessions=sessions), "North", "Winter", 3)
    now = utc_now() - timedelta(minutes=10)
    for n in (2, 3):
        with sessions.begin() as db:
            product = dict(store="A", platform="tmall", sku=f"MOCK-{n}")
            db.add(StoreDaily(**product, day=sample.NOW.date()))
            db.add(Investigation(**product, id=n, date=sample.NOW.date(), alert_type="refund",
                                 owner="admin", status="processing", version=1,
                                 created_at=sample.NOW, updated_at=sample.NOW))
            db.flush()
            db.add(EvidenceSnapshot(store="A", investigation_id=n, source="alert_tasks", source_id=n,
                                    captured_at=sample.NOW, severity="warning",
                                    reason="模拟订单异常", rule_context={}))
        created = now - timedelta(days=2 if n == 2 else 0)
        with sessions() as db, patch.object(plans, "utc_now", return_value=created):
            plans.propose(db, "admin", n, "核对经营订单", 1, plans.DEFAULT_STEPS)
    with sessions() as db:
        plans.change(db, "admin", 3, 1, "approve", now)
    for _ in range(plans.LIMIT):
        now += timedelta(minutes=1)
        claim = plans.claim_step(sessions, lambda: now)
        plans.finish_step(sessions, claim, None, lambda: now)


async def serve():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with tempfile.TemporaryDirectory() as folder:
        password = os.getenv("AURA_DEMO_PASSWORD") or secrets.token_urlsafe(12)
        os.environ.update(
            DATABASE_URL="sqlite:///" + Path(folder, "demo.db").as_posix(),
            ADMIN_USERNAME="admin", ADMIN_DEFAULT_PASSWORD=password, JWT_SECRET=secrets.token_hex(32),
            AD_REPORTS_ENABLED="1", INVESTIGATIONS_ENABLED="1", SCHEDULER_ENABLED="0",
            REDIS_URL=" ", RAG_EMBEDDING_MODEL=" ", HF_HUB_OFFLINE="1",
        )
        # 在导入 main 前隔离数据库，避免初始化日常工作库。
        from app.agents.llm import DeepSeekLLMClient
        from app.main import app

        model = app.state.llm
        if (not isinstance(model, DeepSeekLLMClient) or not model.api_key.strip()
                or urlsplit(model.base_url).hostname != "api.deepseek.com"
                or urlsplit(model.base_url).scheme != "https"):
            raise SystemExit("请配置官方 DeepSeek HTTPS 接口和密钥，练习站未启动。")
        app.state.live_demo = True
        sessions = app.state.sessions
        try:
            seed(sessions)
            port = int(os.getenv("AURA_DEMO_PORT", "18495"))
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False))
            print(f"http://127.0.0.1:{port}/assistant  admin", flush=True)
            if not os.getenv("AURA_DEMO_PASSWORD"):
                print("本次临时密码", password, flush=True)
            asyncio.get_running_loop().call_later(10800, setattr, server, "should_exit", True)
            await server.serve()
        finally:
            sessions.kw["bind"].dispose()


if __name__ == "__main__":
    asyncio.run(serve())

"""隔离的真 HTTP + MCP 冒烟测试，不接收目标 URL 或外部数据库。"""
import asyncio
import os
import secrets
import socket
import sys
import tempfile
from pathlib import Path

import httpx
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DAY = "2026-12-07"
STORE = "测试通勤店"


async def exercise(port, password, sessions):
    from investigation_membership import change

    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as api:
        auth = await api.post("/api/auth/login", json={"username": "trial", "password": password})
        token = auth.raise_for_status().json()["access_token"]
        api.headers["Authorization"] = f"Bearer {token}"
        sample = (ROOT / "tests/fixtures/skills/demo_main.csv").read_bytes()
        upload = await api.post("/imports/operations", files={"file": ("sample.csv", sample)})
        assert upload.raise_for_status().json()["rows"] == 90
        daily = await api.post("/jobs/daily-run", params={"day": DAY, "auto_diagnose": False})
        assert len(daily.raise_for_status().json()["alerts"]) == 2
        with sessions.begin() as db:
            change(db, STORE, "trial", True)

        ads = (ROOT / "tests/fixtures/ads/product_review.csv").read_bytes()
        preview = await api.post("/api/ad-reports/preview", files={"file": ("sample.csv", ads)})
        plan = preview.raise_for_status().json()
        assert all(row["action"] == "new" for row in plan["rows"])
        confirmed = await api.post("/api/ad-reports/confirm", json={"preview_id": plan["preview_id"]})
        confirmed.raise_for_status()
        params = StdioServerParameters(
            command=sys.executable, args=[str(ROOT / "scripts/investigation_mcp.py")],
            env={"AURA_PORT": str(port), "AURA_TOKEN": token, "AURA_INVESTIGATION_WRITE": "1",
                 "AURA_AD_REVIEWS": "1"},
        )
        async with stdio_client(params) as channels, ClientSession(*channels) as client:
            await client.initialize()

            async def call(name, **args):
                result = await client.call_tool(name, args)
                if result.isError or result.structuredContent is None:
                    raise RuntimeError(f"{name} 调用失败或缺少结构化结果")
                data = result.structuredContent
                return data.get("result", data)

            signals = await call("list_signals", store=STORE, day=DAY)
            assert await call("list_ad_scopes", store=STORE, sku="BAG02") == []
            scope, = await call("list_ad_scopes", store=STORE, sku="JKT01")
            report = await call("review_ad_attribution", scope=scope, sku="JKT01", start=DAY, end=DAY)
            assert report["previous"]["metrics"]["acos"]["value"] == "0.200000"
            assert report["current"]["metrics"]["acos"]["value"] == "0.100000"
            assert report["current"]["pending_days"] == [DAY]
            assert report["current"]["sources"][0]["batch_id"] == plan["preview_id"]
            print("PASS: product scope, attribution comparison and source batch via MCP")
            signal = next(item for item in signals if item["sku"] == "BAG02")
            opened = await call("open_investigation", **signal)
            assert opened == await call("open_investigation", **signal)
            assert len(await call("list_investigations")) == 1
            case_id = opened["id"]
            saved = await call("update_investigation", case_id=case_id, version=1, status="needs_data")
            assert saved["version"] == 2 and saved["status"] == "needs_data"
            reset = await api.delete("/jobs/daily-run", params={"day": DAY})
            assert reset.raise_for_status().json()["deleted_alerts"] == 2
            assert await call("get_investigation", case_id=case_id) == saved
            assert saved["evidence"] == opened["evidence"]
            print("PASS: sample import, daily analysis, MCP deduplication, transition and archive recovery")


async def smoke(folder):
    password = secrets.token_urlsafe(24)
    os.environ.update(
        DATABASE_URL=str(URL.create("sqlite", database=str(folder / "trial.db"))),
        JWT_SECRET=secrets.token_urlsafe(32), ADMIN_USERNAME="trial", ADMIN_DEFAULT_PASSWORD=password,
        SCHEDULER_ENABLED="false", INVESTIGATIONS_ENABLED="true", AD_REPORTS_ENABLED="1", REDIS_URL=" ",
        RAG_EMBEDDING_MODEL=" ", HF_HUB_OFFLINE="1", DEEPSEEK_API_KEY=" ", LLM_PROVIDER="missing",
    )
    from app.main import app

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(60):
                while not server.started:
                    if task.done():
                        raise RuntimeError("隔离服务启动失败")
                    await asyncio.sleep(0.05)
                await exercise(port, password, app.state.sessions)
        finally:
            server.should_exit = True
            await task


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("请启用 Python 断言")
    with tempfile.TemporaryDirectory() as temp:
        asyncio.run(smoke(Path(temp)))

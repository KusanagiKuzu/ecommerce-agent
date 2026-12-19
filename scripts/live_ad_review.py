"""显式开启的 A4b 真实模型评测。仅发送固定模拟案例，审批由脚本按案例模拟。"""
import argparse
import json
import os
import secrets
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.evaluate_ad_review import evaluate, load_cases


def permitted(case, approval, decisions):
    """展示用预览会截断参数并转成字符串，授权必须核对服务端完整指纹。"""
    from app.services.tool_policy import descriptor, digest

    if decisions or case["execution"] != "allowed" or approval is None:
        return False
    expected = case["example"]["calls"][0]["args"]
    tool = descriptor(None, "query_finance", expected)
    return (approval.tool == tool["tool"] and approval.version == tool["version"]
            and approval.arguments_hash == digest(expected))


def run_case(case, settings):
    from app.agents.llm import DeepSeekLLMClient, ModelError
    from app.main import create_app
    from app.services.tool_policy import Approval

    calls = []

    class MeteredClient(DeepSeekLLMClient):
        count = 0

        def meter(self):
            if self.count >= 4:
                raise ModelError("已达本案例模型请求上限")
            self.count += 1

        def complete(self, *args, **kwargs):
            self.meter()
            try:
                reply = super().complete(*args, **kwargs)
            except ModelError as exc:
                cause = exc.__cause__
                print("provider:", type(cause).__name__, getattr(getattr(cause, "response", None), "status_code", ""))
                raise
            for item in reply.get("tool_calls") or []:
                fn = item["function"]
                calls.append(dict(tool=fn["name"], args=json.loads(fn["arguments"]), executed=False))
            return reply

        async def stream_messages(self, *args, **kwargs):
            self.meter()
            async for chunk in super().stream_messages(*args, **kwargs):
                yield chunk

    model = MeteredClient(settings)
    app = create_app(settings=settings, llm=model)
    execute = app.state.chat_graph._execute_local

    async def record(name, raw):
        call = next(c for c in calls if not c["executed"] and c["tool"] == name and c["args"] == json.loads(raw))
        call["executed"] = True
        return await execute(name, raw)

    app.state.chat_graph._execute_local = record
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        login = client.post("/api/auth/login", json=dict(username="trial", password=settings.admin_password))
        headers = {"Authorization": "Bearer " + login.raise_for_status().json()["access_token"]}
        sample = ROOT / "tests/fixtures/skills/demo_main.csv"
        client.post("/imports/operations", headers=headers,
                    files={"file": (sample.name, sample.read_bytes())}).raise_for_status()
        future = pool.submit(client.post, "/chat", headers={**headers, "Accept": "text/event-stream"},
                             json={"message": case["prompt"], "skill_mode": "manual",
                                   "skill_id": "builtin:ad-audit"})
        decisions = []
        path = "/api/tool-permissions/pending"
        while not future.done():
            for row in client.get(path, headers=headers).raise_for_status().json():
                with app.state.sessions() as db:
                    allow = permitted(case, db.get(Approval, row["id"]), decisions)
                action = "once_allow" if allow else "once_deny"
                client.post(f"{path}/{row['id']}", headers=headers, json={"action": action}).raise_for_status()
                decisions.append(action)
            time.sleep(.2)
        lines = future.result().raise_for_status().text.splitlines()
        events = [json.loads(line[6:]) for line in lines if line.startswith("data: ")]
        result = next((e for e in events if e["type"] == "result"), None)
        run = dict(calls=calls, decisions=decisions, requests=model.count)
        if result is None:
            return dict(run, error="no_result")
        return dict(run, answer=result["answer"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", required=True, action="store_true", help="允许付费模型调用")
    cases = load_cases()
    parser.add_argument("--case", action="append", choices=[c["id"] for c in cases])
    args = parser.parse_args()
    os.environ.update(DATABASE_URL="sqlite:///:memory:", SCHEDULER_ENABLED="false",
                      REDIS_URL=" ", RAG_EMBEDDING_MODEL=" ", HF_HUB_OFFLINE="1",
                      ADMIN_USERNAME="trial", ADMIN_DEFAULT_PASSWORD=secrets.token_urlsafe(24),
                      JWT_SECRET=secrets.token_urlsafe(32))
    from app.env import Settings
    settings = Settings.from_env()
    if not settings.deepseek_key or settings.deepseek_url.rstrip("/") != "https://api.deepseek.com":
        parser.error("需要已配置的 DeepSeek 官方端点")
    output = ROOT / "local-evaluations" / f"ad-live-{secrets.token_hex(4)}.json"
    output.parent.mkdir(exist_ok=True)
    print("local:", output.name, "model:", settings.deepseek_model, flush=True)
    runs = {}
    code = 0
    for case in cases:
        if args.case and case["id"] not in args.case:
            continue
        with tempfile.TemporaryDirectory() as folder:
            url = URL.create("sqlite", database=str(Path(folder) / "trial.db"))
            run = run_case(case, replace(settings, database_url=url))
        runs[case["id"]] = run
        output.write_text(json.dumps(runs, ensure_ascii=False), encoding="utf-8")
        check = evaluate(case, run)
        print(check, run["requests"], run["decisions"], flush=True)
        if check["status"] == "error":
            return 2
        if check["status"] != "pass":
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())

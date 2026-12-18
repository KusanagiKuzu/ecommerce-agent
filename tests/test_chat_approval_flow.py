"""Exercise approval across the actual HTTP chat, task manager, and finance tool."""
import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_full_system import _auth_headers, _make_settings


class ChatApprovalFlowTests(unittest.TestCase):
    def test_jacket_finance_with_user_approval_and_rejection(self):
        result = self._run_flow("profit-diagnosis", "分析冲锋衣利润", {"sku": "JKT01", "days": 7})
        self.assertEqual(Decimal(str(result["summary"]["net_profit"])), -7000)
        self.assertNotIn("ad_comparison", result)

    def test_ad_review_with_user_approval_and_rejection(self):
        result = self._run_flow("ad-audit", "广告复盘 JKT01 最近两周",
                                {"sku": "JKT01", "days": 14, "compare_ads": True})
        review = result["ad_comparison"]
        self.assertEqual(review["status"], "compared")
        self.assertEqual(review["baseline"]["start"], "2026-11-24")
        self.assertEqual(review["current"]["end"], "2026-12-07")
        self.assertIsNone(review["attributed_acos"])

    def _run_flow(self, role, message, arguments):
        model = Mock(spec=["generate", "complete"])
        model.generate.return_value = "已完成"
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root, patch(
                "app.main.try_build_embedding_service", return_value=None):
            app = create_app(settings=_make_settings(Path(root) / "flow.db"), llm=model)
            with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as worker:
                headers = _auth_headers(client)
                path = Path(__file__).parent / "fixtures/skills/demo_main.csv"
                imported = client.post("/imports/operations", headers=headers,
                                       files={"file": (path.name, path.read_bytes(), "text/csv")})
                self.assertEqual(imported.status_code, 200, imported.text)
                execute = app.state.chat_graph._execute_local
                outputs = []

                async def record(name, args):
                    raw, evidence = await execute(name, args)
                    outputs.append(json.loads(raw, parse_float=Decimal))
                    return raw, evidence

                with patch.object(app.state.chat_graph, "_execute_local", side_effect=record):
                    for mode in ("once_deny", "once_allow"):
                        model.complete.side_effect = [
                            {"tool_calls": [{"id": "call-profit", "function": {
                                "name": "query_finance", "arguments": json.dumps(arguments)}}]},
                            {"content": "已处理"},
                        ]
                        response = worker.submit(client.post, "/chat", headers={
                            **headers, "Accept": "text/event-stream"}, json={
                            "message": message, "skill_mode": "manual",
                            "skill_id": "builtin:" + role})
                        for _ in range(150):
                            rows = client.get("/api/tool-permissions/pending", headers=headers).json()
                            if rows or response.done():
                                break
                            time.sleep(.02)
                        self.assertTrue(rows, response.result().text if response.done() else "missing card")
                        row = rows[0]
                        self.assertEqual(row["arguments"]["sku"], "JKT01")
                        if arguments.get("compare_ads"):
                            self.assertTrue(row["arguments"]["compare_ads"])
                        status = client.get("/chat/sessions/" + row["conversation"] + "/status", headers=headers)
                        self.assertEqual(status.json()["pending_approval_id"], row["id"])
                        self.assertEqual(outputs, [])
                        decision = client.post("/api/tool-permissions/pending/" + row["id"], headers=headers,
                                               json={"action": mode})
                        self.assertEqual(decision.status_code, 200, decision.text)
                        stream = response.result(timeout=10)
                        self.assertEqual(stream.status_code, 200, stream.text)
                        self.assertEqual(len(outputs), int(mode == "once_allow"))
                return outputs[0]

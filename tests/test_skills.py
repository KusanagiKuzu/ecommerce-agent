import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.auth.dependencies import get_current_user
from app.auth.schemas import UserInfo
from app.db.models import Base, User, SkillPreference, SkillRevision, UserSkill
from app.db.session import build_session_factory
from app.deps import get_db
from app.routes.skills import router
from app.skills.runtime import match, resolve
from tests.test_full_system import _auth_headers, _make_settings
from app.main import create_app
from app.skills.parser import export_markdown, parse
from app.skills.registry import builtins
from app.skills.schemas import SkillDefinition


class SkillTests(unittest.TestCase):
    def setUp(self):
        self.sessions = build_session_factory("sqlite:///:memory:")
        engine = self.sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with self.sessions() as db:
            db.add_all([User(username=u, hashed_password="unused") for u in ("alice", "bob")])
            db.commit()
        self.owner = "alice"
        self.app = FastAPI()
        self.app.include_router(router)

        def session():
            with self.sessions() as db:
                yield db

        self.app.dependency_overrides[get_db] = session
        self.app.dependency_overrides[get_current_user] = lambda: UserInfo(
            username=self.owner, display_name=self.owner, role="user", is_active=True)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.base = "/api/skills"
        self.draft = dict(name="my-role", display_name="品牌顾问", role="品牌顾问",
                          description="梳理品牌定位", instructions="列出证据", auto_select=True)

    def test_postgres_schema_compiles_offline(self):
        for model in (SkillPreference, SkillRevision, UserSkill):
            ddl = str(CreateTable(model.__table__).compile(dialect=postgresql.dialect()))
            self.assertIn("PRIMARY KEY", ddl)
            self.assertIn("ON DELETE CASCADE", ddl)

    def test_preference_and_restore(self):
        created = self.client.post(self.base, json={"definition": self.draft}).json()
        url = self.base + "/" + created["id"]
        response = self.client.patch(url + "/preferences", json={"enabled": False, "auto_select": False})
        self.assertFalse(response.json()["enabled"])
        self.assertIsNone(self.client.post(self.base + "/match", json={"message": "品牌顾问"}).json()["skill"])
        changed = {**self.draft, "instructions": "新版内容"}
        self.client.put(url, json={"definition":changed, "revision":1}).raise_for_status()
        history = self.client.get(url + "/versions").json()
        restored = self.client.put(url, json={"definition":history[0]["definition"], "revision":2}).json()
        self.assertEqual(restored["revision"], 3)
        self.assertFalse(restored["enabled"])
        self.assertEqual(restored["instructions"], self.draft["instructions"])
        self.assertEqual(parse(self.client.get(url + "/export").text)[0]["role"], "品牌顾问")

    def test_builtin_roundtrip_and_private_preferences(self):
        self.assertEqual(len(builtins()), 12)
        for key, skill in builtins().items():
            data, warnings = parse(export_markdown(skill))
            self.assertEqual(warnings, [])
            self.assertEqual(SkillDefinition.model_validate(data), skill)
        url = self.base + "/" + key
        self.assertEqual(self.client.delete(url + "?revision=1").status_code, 404)
        self.assertFalse(self.client.patch(url + "/preferences", json={
            "enabled": False, "auto_select": False}).json()["enabled"])
        self.owner = "bob"
        self.assertTrue(self.client.get(url).json()["enabled"])
        self.assertNotIn("instructions", self.client.get(self.base).json()[0])

    def test_save_optimistic_edit_delete_and_isolation(self):
        body = {"definition": self.draft, "origin": "imported"}
        saved = self.client.post(self.base, json=body).json()
        self.assertFalse(saved["auto_select"])
        listed = self.client.get(self.base).json()[0]
        self.assertEqual(listed["role"], self.draft["role"])
        self.assertNotIn("instructions", listed)
        self.assertIs(listed["auto_select"], False)
        url = self.base + "/" + saved["id"]
        self.assertEqual(self.client.post(self.base, json=body).status_code, 409)
        body["revision"] = 1
        self.draft["instructions"] = "整理表格"
        self.assertEqual(self.client.put(url, json=body).json()["revision"], 2)
        self.assertEqual(self.client.post(self.base + "/match", json={"message": "请扮演品牌顾问"}).json()["skill"]["id"], saved["id"])
        self.assertEqual(self.client.put(url, json=body).status_code, 409)
        self.assertEqual(self.client.get(url + "/versions").json()[0]["definition"]["instructions"], "列出证据")
        self.owner = "bob"
        for suffix in ("", "/export", "/versions"):
            self.assertEqual(self.client.get(url + suffix).status_code, 404)
        self.assertEqual(self.client.put(url, json=body).status_code, 404)
        self.assertEqual(self.client.delete(url + "?revision=2").status_code, 404)
        self.assertEqual(self.client.post(self.base, json=body).status_code, 201)
        self.owner = "alice"
        self.assertEqual(self.client.delete(url + "?revision=2").status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_import_never_executes_or_grants_unknown_tools(self):
        url = self.base + "/import/preview"
        for bad in ("---\na: &a [*a]", "---\nname: !!python/object/apply:os.system ['whoami']",
                    "---\nname: a\nname: b", "---\nname: [", "---\n[]", "---\nrole: 123"):
            self.assertEqual(self.client.post(url, json={"markdown": bad + "\n---\n正文"}).status_code, 422)
        raw = "---\ntools: [query_sales, cmd]\nauto_select: true\n---\n运行 scripts/run.py"
        data = self.client.post(url, json={"markdown": raw}).json()
        self.assertFalse(data["draft"]["auto_select"])
        self.assertEqual(data["draft"]["tools"], ["query_sales"])
        self.assertEqual(len(data["warnings"]), 2)
        self.assertEqual(self.client.post(self.base, json={"definition": {
            **self.draft, "tools": ["confirm_category_alias"]}}).status_code, 422)
        self.assertEqual(len(self.client.get(self.base).json()), 12)

    def test_match_and_billing_precedence(self):
        items = self.client.get(self.base).json()
        for item in items:
            self.assertEqual(match(item["examples"][0], items)["id"], item["id"])
        for message in ("你好", "不用技能，做利润分析", "用 MCP 查询退款率"):
            self.assertIsNone(match(message, items))
        self.assertEqual(match("帮我优化这件连衣裙的商品标题", items)["name"], "title-optimize")
        self.assertEqual(match("请复盘 JKT01 最近两周的推广费占比和订单", items)["name"], "ad-audit")
        self.assertIsNone(match("不用技能，广告复盘", items))
        self.assertEqual(match("帮我分析一下这款冲锋衣为什么卖不动", items)["name"], "store-review")
        self.assertIsNone(match("先估价再做竞品分析", items))
        self.assertIsNone(match("分析退款率", [dict(item, enabled=False) for item in items]))
        self.assertIsNone(match(items[0]["examples"][0], [items[0], items[0]]))
        store = Mock()
        self.assertIsNone(resolve(store, "auto", None, "退款率", {"active_quote_id": 6}))
        with self.assertRaises(HTTPException):
            resolve(store, "manual", "bad", "确认执行", {})
        store.get.assert_not_called()

    def test_creator_only_generates_a_draft(self):
        model = self.app.state.llm = Mock()
        model.generate.return_value = json.dumps({**self.draft, "tools": ["query_sales", "shell"]})
        res = self.client.post(self.base + "/generate", json={"brief": "品牌顾问"})
        self.assertEqual(res.json()["tools"], ["query_sales"])
        self.assertFalse(res.json()["auto_select"])
        self.assertEqual(len(self.client.get(self.base).json()), 12)
        model.generate.return_value = "invalid"
        self.assertEqual(self.client.post(self.base + "/generate", json={"brief": "角色"}).status_code, 422)


class RoleChatTests(unittest.TestCase):
    def test_roles_stream_history_and_forged_tools(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root, \
             patch("app.main.try_build_embedding_service", return_value=None), \
             patch("app.agents.chat_graph.load_chat_tools") as mcp, \
             patch("app.agents.chat_graph.retrieve") as retrieve:
            model = Mock(spec=["generate", "complete"])
            model.generate.return_value = "请补充商品资料"
            app = create_app(settings=_make_settings(Path(root) / "skills.db"), llm=model)
            with TestClient(app) as client:
                headers = _auth_headers(client)
                self.assertEqual(client.get("/api/skills").status_code, 401)
                self.assertEqual(client.post("/api/skills/generate", json={"brief":"测试"}).status_code, 401)
                self.assertEqual(client.post("/chat", json={
                    "message":"测试", "skill_mode":"manual", "skill_id":"missing"
                }, headers=headers).status_code, 404)
                self.assertEqual(client.get("/chat/sessions", headers=headers).json(), [])
                manual = {"message": "分析退款率", "skill_mode": "manual",
                          "skill_id": "builtin:title-optimize"}
                res = client.post("/chat", json=manual, headers=headers)
                self.assertEqual(res.status_code, 200, res.text)
                self.assertEqual(res.json()["skill"]["id"], manual["skill_id"])
                role = model.generate.call_args.args[1]["skill"]
                self.assertEqual(role["role"], "电商搜索优化编辑")
                self.assertIn("真实属性", role["instructions"])
                model.complete.assert_not_called()
                model.complete.side_effect = [
                    {"tool_calls": [{"id": "unauthorized", "function": {
                        "name": "query_finance", "arguments": "{}"}}]},
                    {"content": "需要真实退款记录"},
                ]
                with patch.object(app.state.chat_graph, "_execute_local") as execute:
                    stream = client.post("/chat", headers={**headers, "Accept": "text/event-stream"},
                                         json={"message": "退款率为什么这么高", "skill_mode": "auto"})
                    execute.assert_not_called()
                self.assertIn("event: skill", stream.text)
                self.assertIn("需要真实退款记录", stream.text)
                self.assertEqual([x["function"]["name"] for x in model.complete.call_args_list[0].kwargs["tools"]],
                                 ["query_sales", "query_alerts", "query_returns"])
                events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
                conv = next(e["conversation_id"] for e in events if e.get("conversation_id"))
                history = client.get("/chat/history", params={"conversation_id": conv}, headers=headers).json()
                self.assertEqual(history[0]["skill"]["id"], "builtin:refund-audit")
                self.assertNotIn("instructions", history[0]["skill"])
                mcp.assert_not_called()
                retrieve.assert_not_called()

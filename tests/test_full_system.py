from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import URL

from app.agents.orchestrator_graph import classify_intent, extract_entities
from app.env import PROJECT_ROOT, Settings
from app.importers.wechat_article import is_wechat_article_url, parse_wechat_article
from app.main import create_app


class FakeSmartLLM:
    """确定性测试大模型：覆盖同步 JSON 诊断、文案生成、RAG 问答、LangChain 工具调用与 SSE 流式 token。"""

    api_key = "test-fake-key"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def generate(
        self, system_prompt: str, user_prompt: Any, *, structured: bool = False
    ) -> str:
        self.calls.append({"mode": "generate", "system": system_prompt, "user": user_prompt})
        if "root_causes" in system_prompt and "confidence" in system_prompt:
            return (
                "```json\n"
                + json.dumps(
                    {
                        "root_causes": ["核心流量词点击率下滑导致访客减少", "近3日尺码偏小差评拉高退货率"],
                        "actions": ["优化主图卖点与尺码对照表", "针对高转化长尾词补足搜索推广"],
                        "risk_level": "high",
                        "confidence": 0.88,
                    },
                    ensure_ascii=False,
                )
                + "\n```"
            )
        if "商品文案专家" in system_prompt or ("title" in system_prompt and "bullets" in system_prompt):
            return json.dumps(
                {
                    "title": "便携高速手持小风扇 Type-C快充超长续航静音户外桌面降温神器",
                    "bullets": [
                        "无刷静音电机：运行低噪不扰人，办公室与图书馆安心使用，兼顾强劲风力与静音体验。",
                        "超长续航快充：内置大容量电池支持 Type-C 快充，户外通勤全天候清凉不断电。",
                        "五档风力调节：从柔和自然风到强劲冷风一键切换，数显屏幕实时掌握剩余电量。",
                        "轻巧便携机身：可折叠机身轻松放入随身小包，支持手持与桌面立式双场景使用。",
                        "安全加密格栅：细密防夹手风罩可拆卸清洗，居家出行使用更放心。",
                    ],
                    "description": (
                        "这款便携高速手持小风扇专为夏季通勤、户外露营与办公桌面场景打造。"
                        "采用新一代高速无刷电机与涡轮聚风风道，在保持低噪静音运行的同时带来充沛风量。"
                        "机身配备高清电量与档位显示屏，支持五档风速自由切换与 Type-C 快速补电。"
                        "折叠底座设计既能手持随行，也能稳固立于桌面，满足全天候清凉需求。"
                    ),
                    "search_terms": "便携小风扇 手持风扇 静音桌面风扇 户外降温 Type-C快充风扇",
                },
                ensure_ascii=False,
            )
        if "知识库问答助手" in system_prompt:
            if "七天无理由" in system_prompt or "退换货" in system_prompt:
                return "根据售后规范，签收后 7 天内商品完好支持七天无理由退换货，质量问题运费由店铺承担 [资料 1]。"
            return "根据知识库资料，已完成归纳解答 [资料 1]。"
        return f"已收到并处理：{str(user_prompt)[:80]}"

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        structured: bool = False,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        concise: bool = False,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        last = messages[-1]["content"] if messages else ""
        has_tool_msg = any(m.get("role") == "tool" for m in messages)
        if tools and not has_tool_msg and ("经营" in last or "概览" in last or "销量" in last):
            tool_names = {t["function"]["name"] for t in tools}
            # 集合遍历可能随机选中利润或写入工具，导致概览测试等待无人处理的审批。
            chosen = next((name for name in ("local_overview", "query_sales", "query_sku_list")
                           if name in tool_names), tools[0]["function"]["name"])
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_overview_1",
                        "type": "function",
                        "function": {"name": chosen, "arguments": "{}"},
                    }
                ],
            }
        return {
            "role": "assistant",
            "content": "根据店铺经营数据 [本地1]，当前热销 SKU 与异常指标已核对完毕，建议优先补足低库存商品并优化退货率较高款式的尺码说明。",
        }

    async def stream_messages(self, messages: list[dict[str, Any]], *, temperature: float = 0.2):
        chunks = ["根据店铺经营数据 [本地1]，", "建议优先补足低库存 SKU，", "并跟进高退货款评价原因。"]
        for part in chunks:
            yield part

    def as_chat_model(self):
        parent = self

        class _BoundModel:
            def __init__(self, bound_tools=None):
                self._tools = bound_tools or []

            def bind_tools(self, tools):
                return _BoundModel(tools)

            async def ainvoke(self, lc_messages):
                parent.calls.append({"mode": "lc_ainvoke", "count": len(lc_messages)})
                has_tool_output = any(getattr(m, "type", "") == "tool" for m in lc_messages)
                last_text = str(getattr(lc_messages[-1], "content", "")) if lc_messages else ""
                if self._tools and not has_tool_output and ("概览" in last_text or "告警" in last_text):
                    return AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "get_store_overview",
                                "args": {"days": 7},
                                "id": "lc_call_1",
                                "type": "tool_call",
                            }
                        ],
                    )
                return AIMessage(content="店铺近7日经营概览正常，已为您汇总关键销量与库存告警。")

        return _BoundModel()


def _make_settings(db_path: Path) -> Settings:
    return Settings(
        database_url=URL.create("sqlite+pysqlite", database=str(db_path)),
        llm_provider="deepseek",
        deepseek_key="test-fake-key",
        deepseek_model="deepseek-chat",
        scheduler_enabled=False,
    )


def _auth_headers(client: TestClient, username: str = "admin", password: str = "admin123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _build_minimal_docx(paragraphs: list[str]) -> bytes:
    buf = io.BytesIO()
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


class FullSystemTestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_real_database_non_destructive_migration(self) -> None:
        real_db = PROJECT_ROOT / "electric_agent.db"
        self.assertTrue(real_db.exists(), "缺少现有 electric_agent.db")
        copied_db = self.tmp_path / "copied_electric_agent.db"
        shutil.copy2(real_db, copied_db)

        app = create_app(settings=_make_settings(copied_db), llm=FakeSmartLLM())
        with TestClient(app) as client:
            headers = _auth_headers(client)
            status_res = client.get("/api/status", headers=headers)
            self.assertEqual(status_res.status_code, 200)
            status_data = status_res.json()
            self.assertEqual(status_data["user"]["username"], "admin")
            self.assertGreaterEqual(status_data["mcp_enabled"], 1)

            mcp_list = client.get("/api/settings/mcp", headers=headers).json()
            self.assertGreaterEqual(len(mcp_list), 1)

            watches = client.get("/api/competitors", headers=headers).json()
            self.assertGreaterEqual(len(watches), 1)

            sessions = client.get("/chat/sessions", headers=headers).json()
            self.assertGreaterEqual(len(sessions), 10)
            first_history = client.get(
                f"/chat/history?conversation_id={sessions[0]['id']}", headers=headers
            )
            self.assertEqual(first_history.status_code, 200)
            self.assertGreaterEqual(len(first_history.json()), 1)

    def test_02_auth_rbac_user_lifecycle_and_pages(self) -> None:
        app = create_app(settings=_make_settings(self.tmp_path / "auth.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            for page_path in ("/login", "/", "/rag"):
                page = client.get(page_path)
                self.assertEqual(page.status_code, 200)
                self.assertIn('id="root"', page.text)
                self.assertIn("app_theme", page.text)
                self.assertRegex(page.text, r'/static/dist/assets/[^"]+\.css')
                self.assertRegex(page.text, r'/static/dist/assets/[^"]+\.js')

            for api_path in ("/api/status", "/chat/sessions", "/api/rag/documents", "/api/competitors"):
                self.assertEqual(client.get(api_path).status_code, 401)

            self.assertEqual(
                client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code,
                401,
            )
            admin_headers = _auth_headers(client, "admin", "admin123")

            create_res = client.post(
                "/api/auth/admin/users",
                headers=admin_headers,
                json={"username": "alice", "password": "alice123", "display_name": "运营小艾", "role": "user"},
            )
            self.assertIn(create_res.status_code, (200, 201))
            alice_headers = _auth_headers(client, "alice", "alice123")

            me_res = client.get("/api/auth/me", headers=alice_headers)
            self.assertEqual(me_res.status_code, 200)
            self.assertEqual(me_res.json()["display_name"], "运营小艾")

            self.assertEqual(client.get("/api/auth/admin/users", headers=alice_headers).status_code, 403)

            disable_res = client.patch(
                "/api/auth/admin/users/alice",
                headers=admin_headers,
                json={"is_active": False},
            )
            self.assertEqual(disable_res.status_code, 200)
            self.assertEqual(client.get("/api/auth/me", headers=alice_headers).status_code, 401)

            client.patch(
                "/api/auth/admin/users/alice",
                headers=admin_headers,
                json={"is_active": True, "password": "newpassword123"},
            )
            new_alice_headers = _auth_headers(client, "alice", "newpassword123")
            chg = client.post(
                "/api/auth/change-password",
                headers=new_alice_headers,
                json={"old_password": "newpassword123", "new_password": "alice_updated_888"},
            )
            self.assertEqual(chg.status_code, 200)
            _auth_headers(client, "alice", "alice_updated_888")

    def test_03_operations_rules_director_report_and_listing_scoring(self) -> None:
        app = create_app(settings=_make_settings(self.tmp_path / "ops.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            headers = _auth_headers(client)

            rows = ["日期,店铺,SKU,销量,销售额,访客数,订单数,退款订单数,可售库存,评价摘要"]
            for d in range(1, 8):
                rows.append(f"2026-05-0{d},天猫旗舰店,SKU-FAN-01,100,9900,1000,95,2,500,风力大续航久")
            rows.append("2026-05-08,天猫旗舰店,SKU-FAN-01,35,3465,600,30,5,120,包装轻微压痕")
            csv_bytes = ("\uFEFF" + "\r\n".join(rows)).encode("utf-8")

            imp = client.post(
                "/imports/operations",
                headers=headers,
                files={"file": ("ops.csv", csv_bytes, "text/csv")},
            )
            self.assertEqual(imp.status_code, 200)
            self.assertEqual(imp.json()["rows"], 8)

            run_res = client.post("/jobs/daily-run?day=2026-05-08", headers=headers)
            self.assertEqual(run_res.status_code, 200)
            report = run_res.json()
            self.assertEqual(report["day"], "2026-05-08")
            self.assertGreaterEqual(len(report["alerts"]), 2)
            self.assertIn("agent_analysis", report)
            self.assertIn("report", report["agent_analysis"])

            alerts_res = client.get("/alerts?day=2026-05-08", headers=headers)
            self.assertEqual(alerts_res.status_code, 200)
            alert_tasks = alerts_res.json()
            self.assertGreaterEqual(len(alert_tasks), 2)
            first_id = alert_tasks[0]["id"]

            patch_res = client.patch(
                f"/alerts/{first_id}", headers=headers, json={"status": "processing"}
            )
            self.assertEqual(patch_res.status_code, 200)
            self.assertEqual(patch_res.json()["status"], "processing")

            del_res = client.delete("/jobs/daily-run?day=2026-05-08", headers=headers)
            self.assertEqual(del_res.status_code, 200)
            self.assertEqual(client.get("/reports/daily?day=2026-05-08", headers=headers).status_code, 404)
            self.assertIn("2026-05-08", client.get("/reports/dates", headers=headers).json())

            self.assertEqual(client.post("/jobs/daily-run?day=2026-05-08", headers=headers).status_code, 200)

            copy_res = client.post(
                "/api/copy",
                headers=headers,
                json={
                    "product": "便携高速手持小风扇，Type-C快充，五档风力，低噪无刷电机，折叠桌面两用",
                    "keywords": "便携小风扇 手持风扇 静音",
                    "platform": "天猫",
                },
            )
            self.assertEqual(copy_res.status_code, 200)
            copy_data = copy_res.json()
            self.assertTrue(copy_data["title"])
            self.assertGreaterEqual(len(copy_data["bullets"]), 3)
            self.assertIn("quality_score", copy_data)
            self.assertGreater(copy_data["quality_score"]["total_score"], 0)
            self.assertIn(copy_data["quality_score"]["grade"], {"A", "B", "C", "D", "E"})
            self.assertIn("keyword_coverage", copy_data)
            self.assertGreaterEqual(copy_data["keyword_coverage"]["total_keywords"], 2)

    def test_04_orchestrator_intents_memory_and_sse_chat_stream(self) -> None:
        self.assertEqual(classify_intent("当前有哪些 Agent 在工作？"), "agent_status")
        self.assertEqual(classify_intent("MCP 连接状态怎么样？"), "mcp_status")
        self.assertEqual(classify_intent("帮我生成商品文案：便携风扇"), "listing_generation")
        self.assertEqual(classify_intent("排查一下今天店铺异常和退款上升原因"), "ops_diagnosis")
        entities = extract_entities("查一下 B09X123456 在 DE 站点的评论")
        self.assertEqual(entities["asin"], "B09X123456")

        app = create_app(settings=_make_settings(self.tmp_path / "chat.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            admin_headers = _auth_headers(client)
            client.post(
                "/api/auth/admin/users",
                headers=admin_headers,
                json={"username": "bob", "password": "bobpassword", "role": "user"},
            )
            bob_headers = _auth_headers(client, "bob", "bobpassword")

            def _post_sse(headers: dict[str, str], payload: dict[str, Any]) -> list[dict[str, Any]]:
                res = client.post(
                    "/chat",
                    headers={**headers, "Accept": "text/event-stream"},
                    json=payload,
                )
                self.assertEqual(res.status_code, 200)
                events = []
                for frame in res.text.split("\n\n"):
                    for line in frame.splitlines():
                        if line.startswith("data:"):
                            events.append(json.loads(line[5:].strip()))
                return events

            ev_status = _post_sse(admin_headers, {"message": "现在有哪些 Agent 在工作？"})
            result_frame = next(e for e in ev_status if e["type"] == "result")
            conv_id = result_frame["conversation_id"]
            token_text = "".join(e.get("content", "") for e in ev_status if e["type"] == "token")
            self.assertIn("Agent", token_text)

            _post_sse(
                admin_headers,
                {"conversation_id": conv_id, "message": "记住：我们店铺主推类目是便携风扇，目标毛利率 38%"},
            )
            mem_ctx = app.state.memory.build_context(conv_id, user_id="admin")
            self.assertIn("便携风扇", mem_ctx)

            ev_tool = _post_sse(
                admin_headers,
                {"conversation_id": conv_id, "message": "查看我们本地经营数据的整体经营概览"},
            )
            event_types = [e["type"] for e in ev_tool]
            self.assertIn("tool_start", event_types)
            self.assertIn("token", event_types)
            self.assertIn("result", event_types)

            ev_clarify = _post_sse(admin_headers, {"message": "便携风扇最近销量怎么样？"})
            history = client.get(
                f"/chat/history?conversation_id={ev_clarify[-1]['conversation_id']}",
                headers=admin_headers,
            ).json()
            self.assertTrue(any(item.get("data_options") for item in history))

            bob_sessions = client.get("/chat/sessions", headers=bob_headers).json()
            self.assertEqual(bob_sessions, [])

    def test_05_hybrid_rag_upload_folder_wechat_chat_and_automation(self) -> None:
        app = create_app(settings=_make_settings(self.tmp_path / "rag.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            headers = _auth_headers(client)

            empty_chat = client.post("/api/rag/chat", headers=headers, json={"question": "退换货规则是什么？"})
            self.assertEqual(empty_chat.status_code, 200)
            self.assertIn("先上传文档", empty_chat.json()["answer"])

            md_bytes = "# 店铺售后规范\n签收后 7 天内商品完好支持七天无理由退换货，质量问题运费由店铺承担。".encode("utf-8")
            up1 = client.post(
                "/api/rag/upload",
                headers=headers,
                files={"file": ("售后规范.md", md_bytes, "text/markdown")},
            )
            self.assertEqual(up1.status_code, 200)
            self.assertFalse(up1.json()["existing"])
            self.assertGreaterEqual(up1.json()["chunks"], 1)

            up_dup = client.post(
                "/api/rag/upload",
                headers=headers,
                files={"file": ("售后规范_副本.md", md_bytes, "text/markdown")},
            )
            self.assertEqual(up_dup.status_code, 200)
            self.assertTrue(up_dup.json()["existing"])

            docx_bytes = _build_minimal_docx(["抖音直播间话术规范：严禁使用极限词，强调真实续航参数与质保服务。"])
            up_docx = client.post(
                "/api/rag/upload",
                headers=headers,
                files={"file": ("直播话术.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            self.assertEqual(up_docx.status_code, 200)
            self.assertGreaterEqual(up_docx.json()["chunks"], 1)

            kb_folder = self.tmp_path / "kb_docs"
            kb_folder.mkdir()
            (kb_folder / "大促SOP.txt").write_text(
                "618 大促备货原则：核心爆款安全库存不低于 15 天可售天数。", encoding="utf-8"
            )
            folder_res = client.post(
                "/api/rag/import-folder",
                headers=headers,
                json={"folder_path": str(kb_folder)},
            )
            self.assertEqual(folder_res.status_code, 200)
            self.assertEqual(folder_res.json()["imported_files"], 1)

            sample_url = "https://mp.weixin.qq.com/s/AbCdEf123456"
            self.assertTrue(is_wechat_article_url(sample_url))
            sample_html = """
            <html><body>
              <h1 id="activity-name">2026 夏季便携小家电趋势洞察</h1>
              <span id="js_name">电商研究院</span>
              <div id="js_content">
                <p>便携高速风扇在天猫与抖音渠道搜索热度持续攀升，消费者最关注静音表现、续航时长与重量体积。</p>
                <p>建议商家在详情页首屏突出风噪分贝测试与 Type-C 快充实测数据。</p>
              </div>
            </body></html>
            """
            parsed = parse_wechat_article(sample_html, sample_url)
            self.assertEqual(parsed.title, "2026 夏季便携小家电趋势洞察")

            with patch("app.routes.rag.fetch_wechat_article", return_value=parsed):
                wx_res = client.post(
                    "/api/rag/import-wechat",
                    headers=headers,
                    json={"url": sample_url},
                )
            self.assertEqual(wx_res.status_code, 200)
            self.assertEqual(wx_res.json()["title"], "2026 夏季便携小家电趋势洞察")

            hits = client.get("/api/rag/search?q=七天无理由退换货", headers=headers)
            self.assertEqual(hits.status_code, 200)
            self.assertGreaterEqual(len(hits.json()), 1)

            qa = client.post("/api/rag/chat", headers=headers, json={"question": "售后七天无理由退换货规则是什么？"})
            self.assertEqual(qa.status_code, 200)
            self.assertIn("七天无理由", qa.json()["answer"])
            self.assertGreaterEqual(len(qa.json()["sources"]), 1)

            docs = client.get("/api/rag/documents", headers=headers).json()
            self.assertEqual(len(docs), 4)
            del_doc = client.delete(f"/api/rag/documents/{docs[0]['id']}", headers=headers)
            self.assertEqual(del_doc.status_code, 200)
            self.assertEqual(len(client.get("/api/rag/documents", headers=headers).json()), 3)

            tasks = client.get("/api/automation/tasks", headers=headers)
            self.assertEqual(tasks.status_code, 200)
            self.assertGreaterEqual(len(tasks.json()), 2)
            upd = client.patch(
                "/api/automation/tasks/daily_analysis",
                headers=headers,
                json={"schedule_time": "08:30", "enabled": True},
            )
            self.assertEqual(upd.status_code, 200)
            self.assertEqual(upd.json()["task"]["schedule_time"], "08:30")
            trig = client.post("/api/automation/tasks/daily_analysis/run", headers=headers)
            self.assertEqual(trig.status_code, 200)
            self.assertTrue(trig.json()["success"])

    def test_06_chat_routing_and_research_regressions(self) -> None:
        from app.analysis.research import social_posts
        from app.routes.selection import _friendly_source_error

        # 1. Non-lookup / how-to questions must not be hijacked into ops_diagnosis or data_clarification
        self.assertNotEqual(classify_intent("那怎么样才能查到销量呢"), "ops_diagnosis")
        self.assertNotEqual(classify_intent("为什么查不到销量"), "ops_diagnosis")

        # 2. Friendly error translation must never leak raw English / Credits jargon
        err = _friendly_source_error(
            {"code": "insufficient_credits", "message": "Insufficient account Credits", "required": 24, "status": 402}
        )
        self.assertEqual(err["code"], "insufficient_credits")
        self.assertNotIn("Credits", err["message"])
        self.assertIn("管理员", err["message"])

        # 3. social_posts merges parent + detail rows by note_id and extracts engagement + comments
        merged = social_posts(
            {
                "data": [
                    {
                        "note_id": "n1",
                        "title": "迷你风扇实测",
                        "engagement": {"likes": 120, "comments": 15},
                        "source_data": {
                            "note_id": "n1",
                            "title": "迷你风扇实测",
                            "desc": "风力大且静音",
                        },
                        "comments": [{"content": "续航确实不错"}],
                    }
                ],
            }
        )
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["likes"], 120)
        self.assertEqual(merged[0]["comments"], 15)
        self.assertEqual(merged[0]["comment_items"][0]["text"], "续航确实不错")

        # 4. Clicking "查外部市场数据" must not dead-end on "当前 MCP 没有返回平台列表"
        db_path = self.tmp_path / "routing.db"
        app = create_app(settings=_make_settings(db_path), llm=FakeSmartLLM())
        with TestClient(app) as client:
            headers = _auth_headers(client)
            r1 = client.post(
                "/chat",
                headers=headers,
                json={"message": "帮我查一下联想笔记本电脑各个型号和系列的销售情况"},
            )
            self.assertEqual(r1.status_code, 200)
            conv_id = r1.json()["conversation_id"]
            hist = client.get(f"/chat/history?conversation_id={conv_id}", headers=headers).json()
            choice_msg = next((m for m in reversed(hist) if m.get("options")), None)
            if choice_msg:
                r2 = client.post(
                    "/chat",
                    headers=headers,
                    json={
                        "message": "查外部市场数据",
                        "conversation_id": conv_id,
                        "data_choice_id": choice_msg["id"],
                    },
                )
                self.assertEqual(r2.status_code, 200)
                ans2 = r2.json()["answer"]
                self.assertNotIn("没有返回平台列表", ans2)
                self.assertNotIn("MCP", ans2)


if __name__ == "__main__":
    unittest.main()

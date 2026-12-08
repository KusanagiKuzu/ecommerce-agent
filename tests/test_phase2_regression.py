"""Phase 2 全站安全、契约、鉴权隔离与响应式回归测试（全离线，0 外部积分消耗）。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import URL

from app.db.models import CategoryAlias
from app.env import Settings
from app.main import create_app
from app.memory.service import MARKDOWN
from tests.test_full_system import FakeSmartLLM

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "src"


def _make_settings(db_path: Path) -> Settings:
    return Settings(
        database_url=URL.create("sqlite+pysqlite", database=str(db_path)),
        llm_provider="deepseek",
        deepseek_key="test-fake-key",
        deepseek_model="deepseek-chat",
        scheduler_enabled=False,
    )


def _auth_headers(client: TestClient, username: str, password: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _create_user(
    client: TestClient, admin_headers: dict[str, str], username: str, password: str
) -> dict[str, str]:
    res = client.post(
        "/api/auth/admin/users",
        headers=admin_headers,
        json={"username": username, "password": password, "role": "user"},
    )
    assert res.status_code in (200, 201), res.text
    return _auth_headers(client, username, password)


class Phase2RegressionTests(unittest.TestCase):
    def test_all_static_assets_xss_and_markdown_sanitization(self) -> None:
        files = list(SRC.rglob("*.tsx")) + list(SRC.rglob("*.ts"))
        self.assertTrue(files)
        for path in files:
            source = path.read_text(encoding="utf-8")
            self.assertNotRegex(source, r"dangerouslySetInnerHTML|\.innerHTML\s*=|insertAdjacentHTML\(|\beval\(|new Function\(|document\.write\(", str(path))

        # 2. 验证后端 MARKDOWN.render 对 XSS 载荷的转义与阻断
        payloads = [
            "<script>alert(1)</script>",
            '<iframe src="https://evil.example/frame"></iframe>',
            '<img src="x" onerror="alert(1)">',
            "[bad-js](javascript:alert(1))",
            "[bad-data](data:text/html,<script>alert(1)</script>)",
        ]
        for raw in payloads:
            rendered = MARKDOWN.render(raw)
            lowered = rendered.lower()
            self.assertNotIn("<script", lowered)
            self.assertNotIn("<iframe", lowered)
            self.assertNotIn("<img", lowered)
            self.assertNotIn('href="javascript:', lowered)
            self.assertNotIn('href="data:', lowered)
            self.assertNotRegex(lowered, r"<[^>]+onerror\s*=")

        renderer = (SRC / "components/chat/MarkdownContent.tsx").read_text(encoding="utf-8")
        self.assertIn("<ReactMarkdown", renderer)
        self.assertNotRegex(renderer, "rehypeRaw|urlTransform=")
        self.assertIn('rel="noreferrer"', renderer)

    def test_settings_http_auth_401_403_and_secret_redaction(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            with patch("app.main.try_build_embedding_service", return_value=None):
                app = create_app(
                    settings=_make_settings(Path(tmp_dir) / "settings_auth.db"),
                    llm=FakeSmartLLM(),
                )
            with TestClient(app) as client:
                # 1. 未登录一律返回 401
                unauth_requests = [
                    ("GET", "/api/settings/mcp", None),
                    ("POST", "/api/settings/mcp", {"name": "s1", "endpoint": "https://mcp.example.com/sse"}),
                    ("PUT", "/api/settings/mcp/automation", {"connection_id": None}),
                    ("GET", "/api/settings/mcp/cache", None),
                    ("DELETE", "/api/settings/mcp/cache", None),
                    ("GET", "/api/settings/mcp/aliases", None),
                    ("DELETE", "/api/settings/mcp/aliases/1", None),
                    ("PUT", "/api/settings/mcp/1", {"name": "s1", "endpoint": "https://mcp.example.com/sse"}),
                    ("DELETE", "/api/settings/mcp/1", None),
                    ("POST", "/api/settings/mcp/test", {"name": "s1", "endpoint": "https://mcp.example.com/sse"}),
                    ("POST", "/api/settings/mcp/1/test", None),
                    ("POST", "/api/settings/mcp/1/tools/call", {"tool": "ping", "arguments": {}}),
                ]
                for method, path, body in unauth_requests:
                    res = client.request(method, path, json=body)
                    self.assertEqual(res.status_code, 401, f"{method} {path} expected 401, got {res.status_code}")

                admin_headers = _auth_headers(client, "admin", "admin123")
                user_headers = _create_user(client, admin_headers, "alice", "alice123")

                # 2. 预置 HTTP + stdio 连接与 CategoryAlias，验证密钥脱敏与普通用户 403 隔离
                http_secret_key = "secret-bearer-token-value-xyz"
                http_secret_hdr = "secret-header-value-abc"
                http_res = client.post(
                    "/api/settings/mcp",
                    headers=admin_headers,
                    json={
                        "name": "http-mcp",
                        "transport": "streamable_http",
                        "endpoint": "https://mcp.example.com/mcp",
                        "api_key": http_secret_key,
                        "headers": {"X-Api-Token": http_secret_hdr},
                        "enabled": True,
                    },
                )
                self.assertEqual(http_res.status_code, 200, http_res.text)
                http_data = http_res.json()
                self.assertTrue(http_data["has_api_key"])
                self.assertTrue(http_data["has_headers"])
                self.assertNotIn("api_key", http_data)
                self.assertNotIn("headers", http_data)
                self.assertNotIn(http_secret_key, http_res.text)
                self.assertNotIn(http_secret_hdr, http_res.text)

                stdio_secret_env = "stdio-secret-env-token-999"
                stdio_res = client.post(
                    "/api/settings/mcp",
                    headers=admin_headers,
                    json={
                        "name": "stdio-mcp",
                        "transport": "stdio",
                        "command": "python",
                        "args": ["-m", "demo_mcp"],
                        "env": {"DEMO_API_SECRET": stdio_secret_env},
                        "enabled": True,
                    },
                )
                self.assertEqual(stdio_res.status_code, 200, stdio_res.text)
                stdio_data = stdio_res.json()
                stdio_id = stdio_data["id"]
                self.assertTrue(stdio_data["has_env"])
                self.assertEqual(stdio_data["env_keys"], ["DEMO_API_SECRET"])
                self.assertNotIn("env", stdio_data)
                self.assertNotIn(stdio_secret_env, stdio_res.text)

                list_res = client.get("/api/settings/mcp", headers=user_headers)
                self.assertEqual(list_res.status_code, 200)
                for secret in (http_secret_key, http_secret_hdr, stdio_secret_env):
                    self.assertNotIn(secret, list_res.text)
                for item in list_res.json():
                    self.assertNotIn("api_key", item)
                    self.assertNotIn("headers", item)
                    self.assertNotIn("env", item)

                with app.state.sessions() as db:
                    alias = CategoryAlias(
                        platform="pdd",
                        user_term="家用电玩",
                        field="category_l2",
                        canonical_value="游戏机",
                        confirmed=True,
                    )
                    db.add(alias)
                    db.commit()
                    alias_id = alias.id

                # 普通用户可查看缓存与别名，但无权删缓存/删别名及增改删测/调 stdio
                self.assertEqual(client.get("/api/settings/mcp/cache", headers=user_headers).status_code, 200)
                self.assertEqual(client.get("/api/settings/mcp/aliases", headers=user_headers).status_code, 200)

                forbidden_user_calls = [
                    (
                        "POST",
                        "/api/settings/mcp",
                        {"name": "user-stdio", "transport": "stdio", "command": "python", "args": ["-V"]},
                    ),
                    (
                        "PUT",
                        f"/api/settings/mcp/{stdio_id}",
                        {"name": "stdio-mcp", "transport": "stdio", "command": "python", "args": ["-V"]},
                    ),
                    ("DELETE", f"/api/settings/mcp/{stdio_id}", None),
                    (
                        "POST",
                        "/api/settings/mcp/test",
                        {"name": "user-stdio", "transport": "stdio", "command": "python", "args": ["-V"]},
                    ),
                    ("POST", f"/api/settings/mcp/{stdio_id}/test", None),
                    ("POST", f"/api/settings/mcp/{stdio_id}/tools/call", {"tool": "search_products", "arguments": {}}),
                    ("DELETE", "/api/settings/mcp/cache", None),
                    ("DELETE", f"/api/settings/mcp/aliases/{alias_id}", None),
                ]
                for method, path, body in forbidden_user_calls:
                    res = client.request(method, path, headers=user_headers, json=body)
                    self.assertEqual(res.status_code, 403, f"Non-admin {method} {path} expected 403, got {res.status_code}")

    def test_chat_management_http_401_and_delete_isolation(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            with patch("app.main.try_build_embedding_service", return_value=None):
                app = create_app(
                    settings=_make_settings(Path(tmp_dir) / "chat_auth.db"),
                    llm=FakeSmartLLM(),
                )
            with TestClient(app) as client:
                sample_uuid = str(uuid4())
                unauth_calls = [
                    ("GET", "/chat/sessions", None),
                    ("GET", "/chat/sessions/search?q=test", None),
                    ("GET", f"/chat/history?conversation_id={sample_uuid}", None),
                    ("DELETE", "/chat/messages/1", None),
                    ("POST", f"/chat/sessions/{sample_uuid}/truncate", {"message_id": 1, "inclusive": True}),
                    ("GET", f"/chat/sessions/{sample_uuid}/export", None),
                    ("DELETE", f"/chat/sessions/{sample_uuid}", None),
                    ("PATCH", f"/chat/sessions/{sample_uuid}", {"title": "x"}),
                ]
                for method, path, body in unauth_calls:
                    res = client.request(method, path, json=body)
                    self.assertEqual(res.status_code, 401, f"{method} {path} expected 401, got {res.status_code}")

                admin_headers = _auth_headers(client, "admin", "admin123")
                alice_headers = _create_user(client, admin_headers, "alice", "alice123")
                bob_headers = _create_user(client, admin_headers, "bob", "bob123")

                chat_res = client.post(
                    "/chat",
                    headers=alice_headers,
                    json={"message": "现在有哪些 Agent 在工作？"},
                )
                self.assertEqual(chat_res.status_code, 200, chat_res.text)
                alice_conv_id = chat_res.json()["conversation_id"]

                # 跨用户删除隔离：bob 删除 alice 会话必须返回 404，且数据不被破坏
                bob_del = client.delete(f"/chat/sessions/{alice_conv_id}", headers=bob_headers)
                self.assertEqual(bob_del.status_code, 404)

                alice_sessions = client.get("/chat/sessions", headers=alice_headers)
                self.assertEqual(alice_sessions.status_code, 200)
                self.assertEqual([item["id"] for item in alice_sessions.json()], [alice_conv_id])

                alice_history = client.get(
                    f"/chat/history?conversation_id={alice_conv_id}",
                    headers=alice_headers,
                )
                self.assertEqual(alice_history.status_code, 200)
                self.assertGreaterEqual(len(alice_history.json()), 2)

                # 本人删除成功返回 204
                alice_del = client.delete(f"/chat/sessions/{alice_conv_id}", headers=alice_headers)
                self.assertEqual(alice_del.status_code, 204)
                self.assertEqual(client.get("/chat/sessions", headers=alice_headers).json(), [])

    def test_dom_hooks_icons_and_responsive_css_contracts(self) -> None:
        shell = (SRC / "components/layout/AppShell.tsx").read_text(encoding="utf-8")
        for marker in ("lucide-react", "<nav", "<aside", "mobileOpen", "lg:", "app_theme"):
            self.assertIn(marker, shell)

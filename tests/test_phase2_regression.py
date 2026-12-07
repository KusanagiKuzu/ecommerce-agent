"""Phase 2 全站安全、契约、鉴权隔离与响应式回归测试（全离线，0 外部积分消耗）。"""
from __future__ import annotations

import re
import tempfile
import unittest
from html.parser import HTMLParser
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
STATIC_DIR = ROOT / "app" / "static"


class _HtmlAttributeInspector(HTMLParser):
    """Collect tags, attributes, and /static/ links from HTML files."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[tuple[str, dict[str, str]]] = []
        self.static_refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        self.elements.append((tag.lower(), attr_map))
        for key in ("src", "href"):
            val = attr_map.get(key, "")
            if val.startswith("/static/"):
                self.static_refs.append(val)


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
        html_files = sorted(STATIC_DIR.glob("*.html"))
        js_files = sorted(STATIC_DIR.glob("*.js"))
        self.assertTrue(html_files)
        self.assertTrue(js_files)

        # 1. 扫描全部 HTML 与 JS 静态资源，阻断危险 DOM/Eval 模式与内联事件
        for html_path in html_files:
            content = html_path.read_text(encoding="utf-8")
            parser = _HtmlAttributeInspector()
            parser.feed(content)
            parser.close()
            for tag, attrs in parser.elements:
                for attr_name in attrs:
                    self.assertFalse(
                        attr_name.startswith("on"),
                        f"Inline event attribute {attr_name} on <{tag}> forbidden in {html_path.name}",
                    )
            for forbidden in ("eval(", "new Function(", "document.write(", "insertAdjacentHTML("):
                self.assertNotIn(forbidden, content, f"{forbidden} forbidden in {html_path.name}")
            self.assertNotRegex(content, r"\.innerHTML\s*[+]?=", f"innerHTML forbidden in {html_path.name}")

        for js_path in js_files:
            content = js_path.read_text(encoding="utf-8")
            for forbidden in ("eval(", "new Function(", "document.write(", "insertAdjacentHTML("):
                self.assertNotIn(forbidden, content, f"{forbidden} forbidden in {js_path.name}")
            self.assertNotRegex(content, r"\.innerHTML\s*\+=", f"innerHTML += forbidden in {js_path.name}")

            assignments = re.findall(r"\.innerHTML\s*=\s*([^;\n]+)", content)
            if js_path.name == "app.js":
                self.assertTrue(assignments)
                for expr in assignments:
                    clean = expr.strip()
                    self.assertTrue(
                        clean == "entry.rendered" or clean.startswith("markdownToHtml("),
                        f"Non-whitelisted innerHTML assignment in app.js: {clean}",
                    )
            elif js_path.name == "ui.js":
                self.assertTrue(assignments)
                for expr in assignments:
                    self.assertTrue(
                        expr.strip().startswith("markdownToHtml("),
                        f"Non-whitelisted innerHTML assignment in ui.js: {expr}",
                    )
            else:
                self.assertEqual(
                    assignments,
                    [],
                    f"innerHTML assignment forbidden in {js_path.name}: {assignments}",
                )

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

        # 3. 验证前端 ui.js escapeHtml 与 markdownToHtml 源码安全规则
        ui_js = (STATIC_DIR / "ui.js").read_text(encoding="utf-8")
        escape_match = re.search(r"function\s+escapeHtml\s*\([^)]*\)\s*\{([^}]+)\}", ui_js, re.DOTALL)
        self.assertIsNotNone(escape_match, "Missing escapeHtml() in ui.js")
        escape_body = escape_match.group(1)
        for token in ("&amp;", "&lt;", "&gt;", "&quot;", "&#39;"):
            self.assertIn(token, escape_body, f"escapeHtml must escape {token}")

        inline_match = re.search(
            r"function\s+renderInlineMarkdown\s*\([^)]*\)\s*\{(.*?)\n\}",
            ui_js,
            re.DOTALL,
        )
        self.assertIsNotNone(inline_match, "Missing renderInlineMarkdown() in ui.js")
        inline_body = inline_match.group(1)
        self.assertIn("escapeHtml(raw)", inline_body)
        self.assertIn(r"https?:\/\/", inline_body)
        self.assertNotIn("javascript:", inline_body)
        self.assertNotIn("data:", inline_body)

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
        index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        rag_html = (STATIC_DIR / "rag.html").read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        mcp_settings_js = (STATIC_DIR / "mcp-settings.js").read_text(encoding="utf-8")
        auth_check_js = (STATIC_DIR / "auth-check.js").read_text(encoding="utf-8")
        rag_js = (STATIC_DIR / "rag.js").read_text(encoding="utf-8")
        icons_svg = (STATIC_DIR / "icons.svg").read_text(encoding="utf-8")
        theme_css = (STATIC_DIR / "theme.css").read_text(encoding="utf-8")
        styles_css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
        workbench_css = (STATIC_DIR / "workbench.css").read_text(encoding="utf-8")
        rag_css = (STATIC_DIR / "rag.css").read_text(encoding="utf-8")

        # 1. index.html 与 JS 关键 #id 钩子完整性校验
        index_ids = set(re.findall(r'\bid="([^"]+)"', index_html))
        for js_name, js_src, ignored_ids in (
            ("app.js", app_js, {"assistant"}),
            ("mcp-settings.js", mcp_settings_js, set()),
            ("auth-check.js", auth_check_js, set()),
        ):
            refs = set(re.findall(r'["\']#([A-Za-z][A-Za-z0-9_-]*)["\']', js_src)) - ignored_ids
            missing = sorted(refs - index_ids)
            self.assertEqual(missing, [], f"Missing DOM IDs in index.html referenced by {js_name}: {missing}")

        # 2. icons.svg symbol ID 完整性校验
        defined_symbols = set(re.findall(r'<symbol\s+id="([^"]+)"', icons_svg))
        self.assertTrue(defined_symbols)
        for src_name, src_text in (
            ("index.html", index_html),
            ("rag.html", rag_html),
            ("rag.js", rag_js),
        ):
            used_symbols = set(re.findall(r"icons\.svg#([A-Za-z0-9_-]+)", src_text))
            self.assertEqual(
                sorted(used_symbols - defined_symbols),
                [],
                f"Undefined icons.svg symbols in {src_name}",
            )
        for js_symbol in re.findall(r'createSvgUseIcon\(\s*"([A-Za-z0-9_-]+)"', app_js):
            self.assertIn(js_symbol, defined_symbols, f"Undefined icon symbol {js_symbol} in app.js")

        # 3. 静态资源版本参数一致性与文件存在性
        self.assertIn("/static/selection-workbench.css?v=5", index_html)
        self.assertIn("/static/workbench.css?v=18", index_html)
        self.assertIn("/static/app.js?v=21", index_html)
        self.assertIn("./selection-workbench.js?v=4", app_js)
        self.assertIn("/static/rag.css?v=5", rag_html)
        self.assertIn("/static/rag.js?v=5", rag_html)
        for js_name in ("app.js", "rag.js", "mcp-settings.js", "selection-workbench.js"):
            js_text = (STATIC_DIR / js_name).read_text(encoding="utf-8")
            self.assertIn('from "./ui.js"', js_text, f"{js_name} must consistently import ./ui.js")

        for html_name in ("index.html", "login.html", "rag.html"):
            parser = _HtmlAttributeInspector()
            parser.feed((STATIC_DIR / html_name).read_text(encoding="utf-8"))
            parser.close()
            for ref in parser.static_refs:
                rel = ref.removeprefix("/static/").split("?", 1)[0].split("#", 1)[0]
                self.assertTrue((STATIC_DIR / rel).is_file(), f"Missing static file {rel} referenced in {html_name}")

        # 4. 响应式断点、横向滚动容器、主题变量与打印规则契约
        self.assertIn("--app-canvas", theme_css)
        self.assertIn('[data-theme="dark"]', theme_css)
        self.assertIn("var(--app-error-soft)", rag_css)
        self.assertIn("database_dialect", app_js)

        for bp in ("@media (max-width: 960px)", "@media (max-width: 760px)", "@media (max-width: 620px)"):
            self.assertIn(bp, workbench_css, f"Missing responsive breakpoint {bp} in workbench.css")
        self.assertIn("@media (max-width: 960px)", styles_css)

        media_620 = workbench_css.split("@media (max-width: 620px)", 1)[1].split("}", 2)[0]
        self.assertIn("margin-inline: 0", media_620)

        table_wrap_match = re.search(r"(?:^|\n)\.table-wrap\s*\{([^}]+)\}", workbench_css)
        self.assertIsNotNone(table_wrap_match, "Missing .table-wrap rule in workbench.css")
        self.assertIn("overflow-x: auto", table_wrap_match.group(1))
        self.assertIn("max-width: 100%", table_wrap_match.group(1))

        chat_scroll_match = re.search(r"(?:^|\n)\.chat-table-scroll\s*\{([^}]+)\}", workbench_css)
        self.assertIsNotNone(chat_scroll_match, "Missing .chat-table-scroll rule in workbench.css")
        self.assertIn("overflow-x: auto", chat_scroll_match.group(1))
        self.assertIn("max-width: 100%", chat_scroll_match.group(1))
        self.assertIn("@media print", workbench_css)
        print_block = workbench_css.split("@media print", 1)[1]
        self.assertIn("overflow: visible !important", print_block)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "app" / "static"


class _HtmlInspector(HTMLParser):
    """Collect element tags, attributes, ancestors, and local /static/ references."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[dict[str, object]] = []
        self.elements: list[dict[str, object]] = []
        self.static_refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        ancestors = [item["attrs"] for item in self.stack]
        node = {"tag": tag.lower(), "attrs": attr_map, "ancestors": ancestors}
        self.elements.append(node)
        self.stack.append(node)
        for key in ("src", "href"):
            val = attr_map.get(key, "")
            if val.startswith("/static/"):
                self.static_refs.append(val)

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        for idx in range(len(self.stack) - 1, -1, -1):
            if self.stack[idx]["tag"] == lower:
                del self.stack[idx:]
                break


def _parse_html(filename: str) -> _HtmlInspector:
    parser = _HtmlInspector()
    parser.feed((STATIC_DIR / filename).read_text(encoding="utf-8"))
    parser.close()
    return parser


def _find_by_id(inspector: _HtmlInspector, element_id: str) -> dict[str, object] | None:
    for node in inspector.elements:
        if node["attrs"].get("id") == element_id:
            return node
    return None


class StaticDesignSystemTests(unittest.TestCase):
    def setUp(self) -> None:
        self.theme_css = (STATIC_DIR / "theme.css").read_text(encoding="utf-8")
        self.styles_css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
        self.workbench_css = (STATIC_DIR / "workbench.css").read_text(encoding="utf-8")
        self.auth_check_js = (STATIC_DIR / "auth-check.js").read_text(encoding="utf-8")
        self.app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        self.mcp_settings_js = (STATIC_DIR / "mcp-settings.js").read_text(encoding="utf-8")
        self.ui_js = (STATIC_DIR / "ui.js").read_text(encoding="utf-8")
        self.index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        self.login_html = (STATIC_DIR / "login.html").read_text(encoding="utf-8")

    def test_html_static_asset_references_exist(self) -> None:
        for html_file in ("index.html", "login.html", "rag.html"):
            inspector = _parse_html(html_file)
            self.assertTrue(inspector.static_refs, f"{html_file} should reference local /static/ assets")
            for ref in inspector.static_refs:
                rel_path = ref.removeprefix("/static/").split("?", 1)[0].split("#", 1)[0]
                target = STATIC_DIR / rel_path
                self.assertTrue(target.is_file(), f"Missing static asset {ref} referenced in {html_file}")

    def test_theme_css_defines_design_tokens_and_dark_theme(self) -> None:
        required_tokens = [
            "--app-canvas",
            "--app-surface",
            "--app-shadow",
            "--app-line",
            "--app-primary",
            "--app-primary-soft",
            "--app-success",
            "--app-success-soft",
            "--app-warning",
            "--app-warning-soft",
            "--app-error",
            "--app-error-soft",
            "--app-info",
            "--app-info-soft",
            "--app-table-head-bg",
            "--app-code-bg",
        ]
        for token in required_tokens:
            self.assertIn(token, self.theme_css, f"Missing design token {token} in theme.css")

        self.assertIn("#ffffff", self.theme_css.lower())
        dark_match = re.search(r'\[data-theme="dark"\][^{]*\{([^}]+)\}', self.theme_css, re.DOTALL)
        self.assertIsNotNone(dark_match, "Missing [data-theme=\"dark\"] block in theme.css")
        dark_block = dark_match.group(1)
        for token in ("--app-canvas", "--app-surface", "--app-ink", "--app-line", "--app-primary", "--app-code-bg"):
            self.assertIn(token, dark_block, f"Dark theme must override {token}")

    def test_index_html_preserves_hooks_and_adds_safe_theme_toggle(self) -> None:
        inspector = _parse_html("index.html")
        required_ids = [
            "sidebar",
            "sidebar-toggle",
            "sidebar-user-menu",
            "theme-toggle",
            "daily-form",
            "daily-date",
            "daily-output",
            "chat",
            "chat-messages",
            "chat-form",
            "chat-input",
            "chat-send",
            "chat-history-drawer",
            "copy-form",
            "copy-output",
            "watch-form",
            "mcp-manager",
        ]
        for element_id in required_ids:
            self.assertIsNotNone(_find_by_id(inspector, element_id), f"Missing #{element_id} in index.html")

        toggle_node = _find_by_id(inspector, "theme-toggle")
        self.assertIsNotNone(toggle_node)
        self.assertIn("aria-pressed", toggle_node["attrs"])
        self.assertTrue(
            any("sidebar-footer" in anc.get("class", "").split() for anc in toggle_node["ancestors"]),
            "#theme-toggle must be placed inside .sidebar-footer",
        )

        self.assertIn('<link rel="stylesheet" href="/static/theme.css" />', self.index_html)
        self.assertIn('/static/workbench.css?v=14', self.index_html)
        self.assertIn('/static/app.js?v=17', self.index_html)

        for node in inspector.elements:
            for attr_name in node["attrs"]:
                self.assertFalse(attr_name.startswith("on"), f"Inline event handler forbidden: {attr_name}")

    def test_auth_check_and_app_js_theme_persistence_and_xss_hygiene(self) -> None:
        self.assertIn("app_theme", self.auth_check_js)
        self.assertIn("localStorage.getItem", self.auth_check_js)
        self.assertIn("dataset.theme", self.auth_check_js)

        self.assertIn("#theme-toggle", self.app_js)
        self.assertIn("app_theme", self.app_js)
        self.assertIn("localStorage.setItem", self.app_js)
        self.assertIn("dataset.theme", self.app_js)
        self.assertIn("aria-pressed", self.app_js)

        for filename, content in (("auth-check.js", self.auth_check_js), ("app.js", self.app_js)):
            self.assertNotIn("eval(", content, f"eval() forbidden in {filename}")
            self.assertNotIn("document.write(", content, f"document.write() forbidden in {filename}")
            self.assertNotIn("insertAdjacentHTML(", content, f"insertAdjacentHTML() forbidden in {filename}")
            self.assertNotRegex(content, r"\.innerHTML\s*\+=", f"innerHTML += forbidden in {filename}")

    def test_typography_tabular_nums_and_chat_markdown_layout_rules(self) -> None:
        self.assertIn("font-variant-numeric: tabular-nums", self.workbench_css)
        self.assertIn("font-variant-numeric: tabular-nums", self.styles_css)

        md_match = re.search(r"(?:^|\n)\.chat-markdown\s*\{([^}]+)\}", self.workbench_css)
        self.assertIsNotNone(md_match, "Missing .chat-markdown rule in workbench.css")
        md_block = md_match.group(1)
        self.assertIn("max-width: 72ch", md_block)
        self.assertIn("line-height:", md_block)

        self.assertIn(".chat-markdown blockquote", self.workbench_css)
        self.assertIn(".chat-markdown pre > code", self.workbench_css)

        scroll_match = re.search(r"(?:^|\n)\.chat-table-scroll\s*\{([^}]+)\}", self.workbench_css)
        self.assertIsNotNone(scroll_match, "Missing .chat-table-scroll rule in workbench.css")
        scroll_block = scroll_match.group(1)
        self.assertIn("overflow-x: auto", scroll_block)
        self.assertIn("max-width: 100%", scroll_block)

    def test_overview_finance_dashboard_hooks_and_svg_contracts(self) -> None:
        inspector = _parse_html("index.html")
        overview_node = _find_by_id(inspector, "page-overview")
        self.assertIsNotNone(overview_node, "Missing #page-overview")

        for preserved_id in (
            "daily-form",
            "operations-upload",
            "download-template",
            "daily-output",
            "daily-diagnosis",
            "daily-reset",
            "daily-diagnose",
            "daily-date",
        ):
            self.assertIsNotNone(_find_by_id(inspector, preserved_id), f"Missing #{preserved_id}")

        self.assertTrue(
            any(node["attrs"].get("data-tile") for node in inspector.elements),
            "Missing [data-tile] metric hooks",
        )

        for finance_id in (
            "finance-platform-filter",
            "finance-warning-banner",
            "finance-kpi-grid",
            "finance-trend-chart",
        ):
            node = _find_by_id(inspector, finance_id)
            self.assertIsNotNone(node, f"Missing #{finance_id}")
            self.assertTrue(
                any(anc.get("id") == "page-overview" for anc in node["ancestors"]),
                f"#{finance_id} must live inside #page-overview",
            )

        self.assertIn("/operations/finance/overview", self.app_js)
        self.assertIn("/imports/operations/template", self.app_js)
        self.assertIn('document.createElementNS("http://www.w3.org/2000/svg"', self.app_js)
        self.assertIn("字段缺失", self.app_js)
        self.assertIn("数据未录入", self.app_js)
        self.assertIn("loss_making_ad_warning", self.app_js)
        self.assertIn("breakeven_roi", self.app_js)

        for selector in (
            ".finance-warning-banner",
            ".finance-kpi-grid",
            ".finance-kpi-value",
            ".finance-chart-svg",
        ):
            self.assertIn(selector, self.workbench_css)

    def test_mcp_settings_ui_hooks_and_xss_hygiene(self) -> None:
        inspector = _parse_html("index.html")
        manager = _find_by_id(inspector, "mcp-manager")
        self.assertIsNotNone(manager, "Missing #mcp-manager")

        for preserved_id in (
            "mcp-server-list",
            "mcp-form",
            "mcp-test-draft",
            "mcp-tools",
            "mcp-search",
            "mcp-add-server",
            "mcp-list-status",
        ):
            node = _find_by_id(inspector, preserved_id)
            self.assertIsNotNone(node, f"Missing preserved #{preserved_id}")
            self.assertTrue(
                any(anc.get("id") == "mcp-manager" for anc in node["ancestors"]),
                f"#{preserved_id} must live inside #mcp-manager",
            )

        for new_id in (
            "mcp-endpoint-field",
            "mcp-stdio-fields",
            "mcp-stdio-admin-notice",
            "mcp-env-hint",
            "mcp-diagnostic",
            "mcp-cache-alias-panel",
            "mcp-cache-summary",
            "mcp-cache-clear",
            "mcp-alias-search",
            "mcp-alias-platform",
            "mcp-alias-list",
        ):
            node = _find_by_id(inspector, new_id)
            self.assertIsNotNone(node, f"Missing new MCP hook #{new_id}")
            self.assertTrue(
                any(anc.get("id") == "mcp-manager" for anc in node["ancestors"]),
                f"#{new_id} must live inside #mcp-manager",
            )

        has_stdio_option = any(
            node["tag"] == "option"
            and node["attrs"].get("value") == "stdio"
            and any(anc.get("id") == "mcp-form" for anc in node["ancestors"])
            for node in inspector.elements
        )
        self.assertTrue(has_stdio_option, "Missing stdio transport <option> in #mcp-form")

        for field_name in ("name", "transport", "endpoint", "command", "args", "env"):
            has_field = any(
                node["attrs"].get("name") == field_name
                and any(anc.get("id") == "mcp-form" for anc in node["ancestors"])
                for node in inspector.elements
            )
            self.assertTrue(has_field, f"Missing form field [name={field_name}] in #mcp-form")

        self.assertIn("./mcp-settings.js?v=2", self.app_js)
        self.assertIn("diagnostic", self.ui_js)

        for token in (
            "/cache",
            "/aliases",
            "env_keys",
            "has_env",
            "#mcp-diagnostic",
            "#mcp-cache-summary",
            "#mcp-cache-clear",
            "#mcp-alias-search",
            "#mcp-alias-platform",
            "#mcp-alias-list",
        ):
            self.assertIn(token, self.mcp_settings_js)

        for forbidden in ("innerHTML", "insertAdjacentHTML(", "eval(", "new Function(", "document.write("):
            self.assertNotIn(forbidden, self.mcp_settings_js, f"{forbidden} forbidden in mcp-settings.js")

        for selector in (".mcp-stdio-fields", ".mcp-diagnostic", ".mcp-cache-alias-panel"):
            self.assertIn(selector, self.workbench_css)

    def test_p2_s7_export_hooks_and_print_stylesheet_contracts(self) -> None:
        inspector = _parse_html("index.html")
        for element_id, ancestor_id in (
            ("finance-export-csv", "page-overview"),
            ("finance-print-btn", "page-overview"),
            ("chat-export-md", "page-chat"),
            ("chat-print-btn", "page-chat"),
        ):
            node = _find_by_id(inspector, element_id)
            self.assertIsNotNone(node, f"Missing #{element_id} in index.html")
            self.assertTrue(
                any(anc.get("id") == ancestor_id for anc in node["ancestors"]),
                f"#{element_id} must live inside #{ancestor_id}",
            )

        self.assertIn("/operations/finance/export", self.app_js)
        self.assertIn("导出财务 CSV", self.index_html)
        self.assertIn("打印财务看板", self.index_html)
        self.assertIn("导出日报 Markdown (.md)", self.app_js)
        self.assertIn("打印日报", self.app_js)
        self.assertIn("导出对话 (.md)", self.index_html)
        self.assertIn("打印对话", self.index_html)
        self.assertIn("导出结论 (.md)", self.app_js)
        self.assertIn("window.print()", self.app_js)

        self.assertIn("@media print", self.workbench_css)
        print_section = self.workbench_css.split("@media print", 1)[1]
        for required in (
            ".sidebar",
            ".topbar",
            "#chat-history-drawer",
            ".chat-input-form",
            ".toolbar-panel",
            ".chat-message-actions",
            ".finance-toolbar",
            ".dashboard:has(#page-chat.is-visible)",
            ".finance-kpi-grid",
            ".finance-chart-svg",
            "overflow: visible !important",
        ):
            self.assertIn(required, print_section, f"Missing {required} in @media print")

    def test_p3_s1_login_split_layout_password_toggle_and_xss_hygiene(self) -> None:
        inspector = _parse_html("login.html")

        # 1. <head> 引入 auth-check.js 并跳过 /login 跳转
        auth_scripts = [
            node for node in inspector.elements
            if node["tag"] == "script"
            and node["attrs"].get("src") == "/static/auth-check.js"
        ]
        self.assertTrue(auth_scripts, "login.html must include <script src='/static/auth-check.js'>")
        head_match = re.search(r"<head\b[^>]*>(.*?)</head>", self.login_html, re.DOTALL | re.IGNORECASE)
        self.assertIsNotNone(head_match)
        self.assertIn('/static/auth-check.js', head_match.group(1))
        self.assertIn('window.location.pathname === "/login"', self.auth_check_js)

        # 2. 左右分栏结构与移动端单栏降级断点
        self.assertTrue(
            any("login-shell" in node["attrs"].get("class", "").split() for node in inspector.elements),
            "Missing .login-shell container in login.html",
        )
        self.assertTrue(
            any("login-showcase" in node["attrs"].get("class", "").split() for node in inspector.elements),
            "Missing .login-showcase left brand panel in login.html",
        )
        self.assertTrue(
            any("login-pane" in node["attrs"].get("class", "").split() for node in inspector.elements),
            "Missing .login-pane right form panel in login.html",
        )
        self.assertTrue(
            any("showcase-glass-card" in node["attrs"].get("class", "").split() for node in inspector.elements),
            "Missing .showcase-glass-card glassmorphism preview card in login.html",
        )
        for capability in ("多平台财务保本 ROI 核算", "KlearData 大盘与竞品洞察", "多 Agent 协同与知识库"):
            self.assertIn(capability, self.login_html)

        self.assertIn("@media (max-width: 900px)", self.login_html)
        media_900 = self.login_html.split("@media (max-width: 900px)", 1)[1]
        self.assertIn("grid-template-columns: 1fr", media_900)
        self.assertIn("var(--app-focus)", self.login_html)
        self.assertIn("var(--app-focus-ring)", self.login_html)

        # 3. 保留既有表单与登录逻辑钩子
        for element_id, expected_tag in (
            ("login-form", "form"),
            ("username", "input"),
            ("password", "input"),
            ("login-btn", "button"),
            ("err-msg", "p"),
        ):
            node = _find_by_id(inspector, element_id)
            self.assertIsNotNone(node, f"Missing #{element_id} in login.html")
            self.assertEqual(node["tag"], expected_tag)

        self.assertEqual(_find_by_id(inspector, "username")["attrs"].get("name"), "username")
        self.assertEqual(_find_by_id(inspector, "password")["attrs"].get("name"), "password")
        for token in ("safeRedirectTarget", "/api/auth/login", 'localStorage.setItem("access_token"'):
            self.assertIn(token, self.login_html)

        # 4. 密码显隐按钮、静态内联 SVG 与 XSS / 无内联事件规范
        toggle_btn = _find_by_id(inspector, "toggle-password")
        self.assertIsNotNone(toggle_btn, "Missing #toggle-password button in login.html")
        self.assertEqual(toggle_btn["attrs"].get("type"), "button")
        self.assertIn("aria-pressed", toggle_btn["attrs"])
        self.assertIn("aria-label", toggle_btn["attrs"])
        self.assertIn("addEventListener", self.login_html)

        for node in inspector.elements:
            for attr_name in node["attrs"]:
                self.assertFalse(attr_name.startswith("on"), f"Inline event handler forbidden in login.html: {attr_name}")
        for forbidden in (".innerHTML", "insertAdjacentHTML(", "eval(", "document.write("):
            self.assertNotIn(forbidden, self.login_html, f"{forbidden} forbidden in login.html")

    def test_p3_s1_global_shell_sidebar_topbar_hooks_and_responsive_grid(self) -> None:
        inspector = _parse_html("index.html")
        required_shell_ids = (
            "sidebar",
            "sidebar-toggle",
            "sidebar-dismiss",
            "page-title",
            "overview-date-control",
            "daily-date",
            "connections",
            "theme-toggle",
            "sidebar-user-menu",
            "sidebar-user-avatar",
            "sidebar-user-name",
            "sidebar-user-role",
            "sidebar-user-popover",
            "open-password-modal",
            "open-admin-modal",
            "logout-btn",
        )
        for element_id in required_shell_ids:
            self.assertIsNotNone(_find_by_id(inspector, element_id), f"Missing preserved shell hook #{element_id}")

        ws_nodes = [
            node for node in inspector.elements
            if "workspace-status" in node["attrs"].get("class", "").split()
        ]
        self.assertTrue(ws_nodes, "Missing .workspace-status in index.html")
        self.assertTrue(
            any("sidebar-footer" in anc.get("class", "").split() for anc in ws_nodes[0]["ancestors"]),
            ".workspace-status must live inside .sidebar-footer",
        )

        # 8px 栅格与克制边框/阴影契约
        for space_token in ("--app-space-1", "--app-space-2", "--app-space-3", "--app-space-4", "--app-space-6", "--app-space-8"):
            self.assertIn(space_token, self.theme_css)
        for css_token in ("var(--app-space-", "var(--app-line)", "var(--app-shadow", ".sidebar-footer", ".sidebar-user-card", ".topbar"):
            self.assertIn(css_token, self.workbench_css)

        # styles.css 不再包含废弃的 topbar height: 0 折叠覆盖
        self.assertNotIn("顶部工具栏已移除展示内容", self.styles_css)
        for bp in ("@media (max-width: 960px)", "@media (max-width: 760px)", "@media (max-width: 620px)"):
            self.assertIn(bp, self.workbench_css)
        media_620 = self.workbench_css.split("@media (max-width: 620px)", 1)[1].split("}", 2)[0]
        self.assertIn("margin-inline: 0", media_620)


if __name__ == "__main__":
    unittest.main()

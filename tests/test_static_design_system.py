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
        self.selection_workbench_css = (STATIC_DIR / "selection-workbench.css").read_text(encoding="utf-8")
        self.selection_workbench_js = (STATIC_DIR / "selection-workbench.js").read_text(encoding="utf-8")
        self.auth_check_js = (STATIC_DIR / "auth-check.js").read_text(encoding="utf-8")
        self.app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        self.mcp_settings_js = (STATIC_DIR / "mcp-settings.js").read_text(encoding="utf-8")
        self.ui_js = (STATIC_DIR / "ui.js").read_text(encoding="utf-8")
        self.index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        self.login_html = (STATIC_DIR / "login.html").read_text(encoding="utf-8")
        self.rag_html = (STATIC_DIR / "rag.html").read_text(encoding="utf-8")
        self.rag_css = (STATIC_DIR / "rag.css").read_text(encoding="utf-8")
        self.rag_js = (STATIC_DIR / "rag.js").read_text(encoding="utf-8")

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
        self.assertIn('/static/selection-workbench.css?v=5', self.index_html)
        self.assertIn('/static/workbench.css?v=18', self.index_html)
        self.assertIn('/static/app.js?v=21', self.index_html)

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

        self.assertIn("./mcp-settings.js?v=3", self.app_js)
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

    def test_p3_s2_finance_dashboard_grid_colors_readout_import_collapse_and_calculator_copy(self) -> None:
        # 1. 3x2 均衡 KPI 网格断点与副标题单行不折断
        kpi_grid_match = re.search(r"(?:^|\n)\.finance-kpi-grid\s*\{([^}]+)\}", self.workbench_css)
        self.assertIsNotNone(kpi_grid_match, "Missing .finance-kpi-grid rule in workbench.css")
        kpi_grid_block = kpi_grid_match.group(1)
        self.assertIn("repeat(3, minmax(0, 1fr))", kpi_grid_block)
        self.assertNotIn("auto-fit", kpi_grid_block)

        media_960_tail = self.workbench_css.split("@media (max-width: 960px)", 2)[-1]
        self.assertIn("repeat(2, minmax(0, 1fr))", media_960_tail)
        media_620_tail = self.workbench_css.split("@media (max-width: 620px)", 2)[-1]
        self.assertIn("minmax(0, 1fr)", media_620_tail)

        kpi_sub_match = re.search(r"(?:^|\n)\.finance-kpi-sub\s*\{([^}]+)\}", self.workbench_css)
        self.assertIsNotNone(kpi_sub_match, "Missing .finance-kpi-sub rule in workbench.css")
        self.assertIn("white-space: nowrap", kpi_sub_match.group(1))

        # 2. 头部单行工具栏高度对齐与响应式折行
        self.assertIn(".finance-toolbar .finance-filter-field select", self.workbench_css)
        self.assertIn("min-height: 36px", self.workbench_css)

        # 3. 4 色趋势图图例与 SVG 色值（柔蓝柱 + 翠绿 #10b981 + 靛紫 #7c3aed + 琥珀橙 #f59e0b）
        css_lower = self.workbench_css.lower()
        js_lower = self.app_js.lower()
        for hex_color in ("#10b981", "#7c3aed", "#f59e0b"):
            self.assertIn(hex_color, css_lower, f"Missing {hex_color} in workbench.css")
            self.assertIn(hex_color, js_lower, f"Missing {hex_color} in app.js")
        self.assertIn("--finance-color-sales", self.workbench_css)
        self.assertIn("--finance-color-sales-fill", self.app_js)

        # 4. 趋势图底部汇总条柔和胶囊样式与安全 DOM 构建
        for selector in (".finance-chart-readout", ".readout-date", ".readout-pill", ".readout-dot"):
            self.assertIn(selector, self.workbench_css)
        self.assertIn("renderDayReadout", self.app_js)
        for token in ("字段缺失", "数据未录入", "loss_making_ad_warning", "breakeven_roi"):
            self.assertIn(token, self.app_js)

        # 5. 低频「经营数据导入」折叠为默认收起的 <details>，且保留全部 #page-overview 钩子与打印规则
        inspector = _parse_html("index.html")
        import_details = [
            node for node in inspector.elements
            if node["tag"] == "details"
            and "operations-import-details" in node["attrs"].get("class", "").split()
        ]
        self.assertEqual(len(import_details), 1, "Expected single .operations-import-details <details> panel")
        self.assertNotIn("open", import_details[0]["attrs"], "Import <details> must be collapsed by default")
        self.assertTrue(
            any(anc.get("id") == "page-overview" for anc in import_details[0]["ancestors"]),
            ".operations-import-details must live inside #page-overview",
        )
        for import_hook in ("operations-upload", "download-template"):
            hook_node = _find_by_id(inspector, import_hook)
            self.assertIsNotNone(hook_node, f"Missing #{import_hook}")
            self.assertTrue(
                any("operations-import-details" in anc.get("class", "").split() for anc in hook_node["ancestors"]),
                f"#{import_hook} must reside inside .operations-import-details",
            )

        for overview_hook in (
            "finance-platform-filter",
            "finance-warning-banner",
            "finance-notice-banner",
            "finance-kpi-grid",
            "finance-trend-chart",
            "finance-export-csv",
            "finance-print-btn",
            "finance-export-status",
            "daily-form",
            "operations-upload",
            "download-template",
            "daily-output",
            "daily-diagnosis",
            "daily-reset",
            "daily-diagnose",
            "daily-date",
        ):
            self.assertIsNotNone(_find_by_id(inspector, overview_hook), f"Missing #{overview_hook}")
        self.assertTrue(any(node["attrs"].get("data-tile") for node in inspector.elements))
        print_section = self.workbench_css.split("@media print", 1)[1]
        self.assertIn(".business-panel:has(#operations-upload)", print_section)

        # 6. calculator.py 反幻觉提示语移除开发术语“返回 None”并保留字段英文括号名
        from types import SimpleNamespace
        from decimal import Decimal
        from app.metrics.calculator import calculate_finance_metrics

        sample_metrics = calculate_finance_metrics([
            SimpleNamespace(
                sales=Decimal("1000.00"),
                product_cost=None,
                ad_spend=Decimal("200.00"),
                platform_fee=Decimal("50.00"),
                logistics_fee=None,
                refund_amount=Decimal("100.00"),
            )
        ])
        notice = sample_metrics["missing_notice"] or ""
        self.assertTrue(notice)
        self.assertNotIn("返回 None", notice)
        self.assertNotIn("返回None", notice)
        self.assertIn("严禁按 0 估算", notice)
        self.assertIn("(product_cost)", notice)
        self.assertIn("(logistics_fee)", notice)

        calculator_src = (ROOT / "app" / "metrics" / "calculator.py").read_text(encoding="utf-8")
        for field_token in ("(sales)", "(product_cost)", "(ad_spend)", "(platform_fee)", "(logistics_fee)", "(refund_amount)"):
            self.assertIn(field_token, calculator_src)

    def test_p3_s4_competitors_selection_and_listing_contracts(self) -> None:
        inspector = _parse_html("index.html")

        # 1. 「市场商品动态」首屏聚焦：添加关注商品收拢为折叠抽屉，保留全部 DOM 钩子
        toggle_btn = _find_by_id(inspector, "watch-add-toggle")
        drawer_node = _find_by_id(inspector, "watch-add-drawer")
        close_btn = _find_by_id(inspector, "watch-add-close")
        self.assertIsNotNone(toggle_btn, "Missing #watch-add-toggle")
        self.assertIsNotNone(drawer_node, "Missing #watch-add-drawer")
        self.assertIsNotNone(close_btn, "Missing #watch-add-close")
        self.assertEqual(toggle_btn["attrs"].get("aria-expanded"), "false")
        self.assertEqual(toggle_btn["attrs"].get("aria-controls"), "watch-add-drawer")
        self.assertIn("hidden", drawer_node["attrs"], "#watch-add-drawer must be collapsed by default")
        self.assertTrue(
            any(anc.get("data-panel") == "competitors" for anc in drawer_node["ancestors"]),
            "#watch-add-drawer must live inside [data-panel='competitors']",
        )

        for watch_hook in (
            "watch-product-search",
            "watch-product-results",
            "watch-form",
            "watch-analysis-form",
            "watch-analysis-summary",
            "watch-analysis-report",
            "watch-mode",
            "watch-automation-form",
            "watches",
            "watch-history",
        ):
            self.assertIsNotNone(_find_by_id(inspector, watch_hook), f"Missing #{watch_hook}")

        for drawer_child in ("watch-product-search", "watch-product-results", "watch-form", "watch-add-close"):
            node = _find_by_id(inspector, drawer_child)
            self.assertTrue(
                any(anc.get("id") == "watch-add-drawer" for anc in node["ancestors"]),
                f"#{drawer_child} must live inside #watch-add-drawer",
            )

        for field_name in ("product_type", "name", "url"):
            has_field = any(
                node["attrs"].get("name") == field_name
                and any(anc.get("id") == "watch-form" for anc in node["ancestors"])
                for node in inspector.elements
            )
            self.assertTrue(has_field, f"Missing [name={field_name}] inside #watch-form")

        # 确认商品变动分析与关注商品列表在 HTML 中处于非隐藏可见面板，且位于抽屉之后
        drawer_pos = self.index_html.index('id="watch-add-drawer"')
        analysis_pos = self.index_html.index('id="watch-analysis-form"')
        watches_pos = self.index_html.index('id="watches"')
        self.assertLess(drawer_pos, analysis_pos)
        self.assertLess(analysis_pos, watches_pos)

        # 2. JS 交互契约：useWatchProduct 必须先展开抽屉再填充与聚焦
        self.assertIn("setWatchAddDrawer", self.app_js)
        use_watch_match = re.search(
            r"function\s+useWatchProduct\s*\([^)]*\)\s*\{(.*?)\n\}",
            self.app_js,
            re.DOTALL,
        )
        self.assertIsNotNone(use_watch_match, "Missing useWatchProduct() in app.js")
        use_watch_body = use_watch_match.group(1)
        self.assertIn("setWatchAddDrawer(true)", use_watch_body)
        self.assertLess(use_watch_body.index("setWatchAddDrawer(true)"), use_watch_body.index(".focus()"))

        # 3. 「商品变动分析」与选品表格防折行 + 数字右对齐等宽契约
        self.assertIn("numericCols", self.ui_js)
        self.assertIn("num-cell", self.ui_js)
        self.assertIn("watch-analysis-table-wrap", self.app_js)
        self.assertIn("numericCols:", self.app_js)
        self.assertIn("numericCols:", self.selection_workbench_js)

        for css_rule in (
            "th.num-cell",
            "td.num-cell",
            "#watch-analysis-summary th",
            "#watch-analysis-summary th:not(:first-child)",
            "white-space: nowrap",
            "text-align: right",
            "font-variant-numeric: tabular-nums",
            ".competitors-toolbar",
            ".watch-add-drawer",
        ):
            self.assertIn(css_rule, self.workbench_css, f"Missing {css_rule} in workbench.css")

        self.assertIn("white-space: nowrap", self.selection_workbench_css)
        self.assertIn("font-variant-numeric: tabular-nums", self.selection_workbench_css)
        self.assertNotIn("linear-gradient(180deg, #fff, #fafbfe)", self.selection_workbench_css)

        # 4. 统一市场趋势/商品开发洞察/文案评分视觉与主按钮 Design Tokens 优先级
        self.assertIn(".listing-generate-button", self.workbench_css)
        listing_btn_match = re.search(
            r"\.primary-button\.listing-generate-button,\s*\.listing-generate-button\s*\{([^}]+)\}",
            self.workbench_css,
            re.DOTALL,
        )
        self.assertIsNotNone(listing_btn_match, "workbench.css must override .listing-generate-button")
        self.assertIn("var(--app-primary)", listing_btn_match.group(1))
        self.assertNotIn("#f97316", self.workbench_css.lower())
        self.assertNotIn("#ea580c", self.workbench_css.lower())

        for selector in (".selection-empty", ".report-output:empty", ".empty-state"):
            self.assertIn(selector, self.workbench_css)

        # 5. XSS 安全守卫：selection-workbench.js 保持零 innerHTML / eval / insertAdjacentHTML
        self.assertIn("./selection-workbench.js?v=4", self.app_js)
        for forbidden in ("innerHTML", "insertAdjacentHTML(", "eval(", "new Function(", "document.write("):
            self.assertNotIn(forbidden, self.selection_workbench_js, f"{forbidden} forbidden in selection-workbench.js")

    def test_p3_s5_mcp_settings_and_rag_design_system_contracts(self) -> None:
        # 1. MCP「本地查询缓存与类目别名」标题与说明纵向堆叠，禁止单字折行
        self.assertIn('id="mcp-cache-alias-panel"', self.index_html)
        heading_match = re.search(
            r"#mcp-manager\s+\.section-heading,\s*\.mcp-cache-alias-panel\s+\.section-heading\s*\{([^}]+)\}",
            self.workbench_css,
            re.DOTALL,
        )
        self.assertIsNotNone(heading_match, "Missing vertical stacking override for .mcp-cache-alias-panel .section-heading")
        heading_block = heading_match.group(1)
        self.assertIn("flex-direction: column", heading_block)
        self.assertIn("align-items: flex-start", heading_block)
        self.assertIn("gap: var(--app-space-1)", heading_block)
        self.assertIn("white-space: normal", self.workbench_css)

        # 2. MCP 缓存统计 4 列均衡网格与响应式断点、数值等宽
        cache_grid_match = re.search(r"(?:^|\n)\.mcp-cache-metrics\s*\{([^}]+)\}", self.workbench_css)
        self.assertIsNotNone(cache_grid_match, "Missing .mcp-cache-metrics rule in workbench.css")
        self.assertIn("repeat(4, minmax(0, 1fr))", cache_grid_match.group(1))
        self.assertNotIn("auto-fit", cache_grid_match.group(1))

        media_960_tail = self.workbench_css.split("@media (max-width: 960px)", 2)[-1]
        self.assertIn(".mcp-cache-metrics", media_960_tail)
        self.assertIn("repeat(2, minmax(0, 1fr))", media_960_tail)
        media_620_tail = self.workbench_css.split("@media (max-width: 620px)", 2)[-1]
        self.assertIn(".mcp-cache-metrics", media_620_tail)
        self.assertIn("minmax(0, 1fr)", media_620_tail)

        # 3. MCP 服务器卡片语义化状态徽章、明细表防折行/numericCols 与零 XSS
        self.assertIn("./mcp-settings.js?v=3", self.app_js)
        for token in (
            "mcp-server-title-row",
            "mcp-server-badges",
            "mcp-status-badge",
            "mcp-transport-badge",
            "badge-pill",
            "numericCols: [2, 3]",
            "numericCols: [5]",
            'from "./ui.js"',
        ):
            self.assertIn(token, self.mcp_settings_js, f"Missing {token} in mcp-settings.js")

        for css_token in (
            ".mcp-server-title-row",
            ".mcp-status-badge",
            ".mcp-cache-alias-panel .table-wrap",
            ".mcp-cache-alias-panel th",
            ".mcp-cache-alias-panel :is(th, td).num-cell",
        ):
            self.assertIn(css_token, self.workbench_css, f"Missing {css_token} in workbench.css")

        for forbidden in ("innerHTML", "insertAdjacentHTML(", "eval(", "new Function(", "document.write("):
            self.assertNotIn(forbidden, self.mcp_settings_js, f"{forbidden} forbidden in mcp-settings.js")

        # 4. 业务知识库 rag.html / rag.css / rag.js 视觉 Tokens、深色主题与安全契约
        rag_inspector = _parse_html("rag.html")
        for node in rag_inspector.elements:
            for attr_name in node["attrs"]:
                self.assertFalse(attr_name.startswith("on"), f"Inline event handler forbidden in rag.html: {attr_name}")

        for req_id in ("theme-toggle", "knowledge-results", "rag-empty-state", "documents", "stat-badge"):
            self.assertIsNotNone(_find_by_id(rag_inspector, req_id), f"Missing #{req_id} in rag.html")
        for req_attr in ("data-rag-panel", "data-view", "data-query-mode"):
            self.assertTrue(
                any(req_attr in node["attrs"] for node in rag_inspector.elements),
                f"Missing [{req_attr}] hook in rag.html",
            )

        self.assertIn('<link rel="stylesheet" href="/static/theme.css" />', self.rag_html)
        self.assertIn('<link rel="stylesheet" href="/static/rag.css?v=5" />', self.rag_html)
        self.assertIn('<script src="/static/rag.js?v=5" type="module"></script>', self.rag_html)

        rag_css_lower = self.rag_css.lower()
        for legacy_purple in ("#723cf9", "#8d34f9", "#5f2bd0"):
            self.assertNotIn(legacy_purple, rag_css_lower, f"Legacy purple {legacy_purple} must be removed from rag.css")

        for token in (
            "--app-canvas",
            "--app-surface",
            "--app-primary",
            "--app-primary-strong",
            "--app-line",
            "--app-space-",
            "--app-error-soft",
            '[data-theme="dark"]',
            ".rag-markdown th",
            "white-space: nowrap",
            "font-variant-numeric: tabular-nums",
            "#rag-empty-state",
            ".theme-toggle-btn",
        ):
            self.assertIn(token, self.rag_css, f"Missing {token} in rag.css")

        for js_token in ("app_theme", "#theme-toggle", "localStorage.setItem", "dataset.theme", "rag-empty-state"):
            self.assertIn(js_token, self.rag_js, f"Missing {js_token} in rag.js")
        for forbidden in ("innerHTML", "insertAdjacentHTML(", "eval(", "new Function(", "document.write("):
            self.assertNotIn(forbidden, self.rag_js, f"{forbidden} forbidden in rag.js")


if __name__ == "__main__":
    unittest.main()

"""Phase 3 视觉一致性、深浅色 WCAG 对比度、安全与响应式全站回归测试（全离线，0 外部接口调用）。"""
from __future__ import annotations

import ast
import re
import unittest
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

from app.metrics.calculator import calculate_finance_metrics

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "app" / "static"


class _HtmlInspector(HTMLParser):
    """Collect HTML tags, attributes, ancestors, and /static/ links."""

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


def _srgb_channel_to_linear(channel_255: int) -> float:
    channel = channel_255 / 255.0
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def _relative_luminance(hex_color: str) -> float:
    clean = hex_color.strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(ch * 2 for ch in clean)
    if len(clean) != 6:
        raise ValueError(f"Unsupported hex color: {hex_color}")
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    return (
        0.2126 * _srgb_channel_to_linear(r)
        + 0.7152 * _srgb_channel_to_linear(g)
        + 0.0722 * _srgb_channel_to_linear(b)
    )


def _wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _relative_luminance(fg_hex)
    l2 = _relative_luminance(bg_hex)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def _extract_hex_tokens(css_block: str) -> dict[str, str]:
    return dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\b", css_block))


class Phase3RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.theme_css = (STATIC_DIR / "theme.css").read_text(encoding="utf-8")
        self.styles_css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
        self.workbench_css = (STATIC_DIR / "workbench.css").read_text(encoding="utf-8")
        self.selection_css = (STATIC_DIR / "selection-workbench.css").read_text(encoding="utf-8")
        self.rag_css = (STATIC_DIR / "rag.css").read_text(encoding="utf-8")
        self.index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        self.login_html = (STATIC_DIR / "login.html").read_text(encoding="utf-8")
        self.rag_html = (STATIC_DIR / "rag.html").read_text(encoding="utf-8")
        self.app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        self.ui_js = (STATIC_DIR / "ui.js").read_text(encoding="utf-8")
        self.auth_check_js = (STATIC_DIR / "auth-check.js").read_text(encoding="utf-8")
        self.mcp_settings_js = (STATIC_DIR / "mcp-settings.js").read_text(encoding="utf-8")
        self.selection_js = (STATIC_DIR / "selection-workbench.js").read_text(encoding="utf-8")
        self.rag_js = (STATIC_DIR / "rag.js").read_text(encoding="utf-8")

    def test_theme_wcag_contrast_and_dark_coverage(self) -> None:
        root_match = re.search(r":root\s*\{([^}]+)\}", self.theme_css, re.DOTALL)
        dark_match = re.search(r'\[data-theme="dark"\][^{]*\{([^}]+)\}', self.theme_css, re.DOTALL)
        self.assertIsNotNone(root_match, "Missing :root block in theme.css")
        self.assertIsNotNone(dark_match, 'Missing [data-theme="dark"] block in theme.css')

        light_tokens = _extract_hex_tokens(root_match.group(1))
        dark_tokens = _extract_hex_tokens(dark_match.group(1))

        # 1. 浅色与深色模式主文字 / 辅助文字与画布 / 表面 / 抬升表面 WCAG AA >= 4.5:1
        for mode_name, tokens in (("light", light_tokens), ("dark", dark_tokens)):
            for fg_var in ("--app-ink", "--app-text", "--app-primary", "--app-table-head-ink", "--app-code-ink"):
                self.assertIn(fg_var, tokens, f"Missing {fg_var} in {mode_name} theme")
                for bg_var in ("--app-canvas", "--app-surface", "--app-surface-elevated", "--app-soft"):
                    self.assertIn(bg_var, tokens, f"Missing {bg_var} in {mode_name} theme")
                    ratio = _wcag_contrast_ratio(tokens[fg_var], tokens[bg_var])
                    self.assertGreaterEqual(
                        ratio,
                        4.5,
                        f"{mode_name} {fg_var} ({tokens[fg_var]}) on {bg_var} ({tokens[bg_var]}) "
                        f"contrast {ratio:.2f}:1 < 4.5:1",
                    )

        # 2. selection-workbench.css / rag.css / workbench.css / login.html 深色模式 Token 覆盖
        for forbidden_light in (
            "background: #fff;",
            "background: #fafbfe",
            "background: #fbfcfe",
            "background: #f3f0ff",
            "background: #eef1f6",
            "background: #fff9ed",
            "background: #fff3f4",
            "background: #effbf7",
            "color: #4f5b70",
            "color: #4d586c",
            "color: #5d687b",
            "color: #697386",
            "color: #5536da",
            "color: #4f39b6",
        ):
            self.assertNotIn(
                forbidden_light,
                self.selection_css,
                f"Hardcoded light style {forbidden_light!r} must use --app-* token in selection-workbench.css",
            )

        for required_token in (
            "var(--app-surface",
            "var(--app-text",
            "var(--app-control",
            "var(--app-primary-soft",
            "var(--app-primary-border",
            "var(--app-table-head-bg",
            "var(--app-code-bg",
            "var(--app-code-ink",
            "var(--app-backdrop",
        ):
            self.assertIn(required_token, self.selection_css, f"Missing {required_token} in selection-workbench.css")

        self.assertIn('[data-theme="dark"]', self.rag_css)
        for token in ("var(--app-canvas)", "var(--app-surface)", "var(--app-surface-elevated)", "var(--app-ink)"):
            self.assertIn(token, self.rag_css, f"Missing {token} in rag.css")

        self.assertIn('[data-theme="dark"]', self.workbench_css)
        for token in ("var(--app-canvas)", "var(--app-surface)", "var(--app-ink)", "var(--app-line)"):
            self.assertIn(token, self.workbench_css, f"Missing {token} in workbench.css")

        self.assertIn('/static/auth-check.js', self.login_html)
        self.assertIn('/static/theme.css', self.login_html)
        for token in ("var(--app-canvas)", "var(--app-surface)", "var(--app-soft)", "var(--app-ink)"):
            self.assertIn(token, self.login_html, f"Missing {token} in login.html")

    def test_phase3_visual_contracts_and_calculator_copy(self) -> None:
        # 1. 3x2 .finance-kpi-grid 均衡网格与响应式降级
        kpi_grid_match = re.search(r"(?:^|\n)\.finance-kpi-grid\s*\{([^}]+)\}", self.workbench_css)
        self.assertIsNotNone(kpi_grid_match, "Missing .finance-kpi-grid in workbench.css")
        self.assertIn("repeat(3, minmax(0, 1fr))", kpi_grid_match.group(1))
        self.assertNotIn("auto-fit", kpi_grid_match.group(1))
        self.assertIn("repeat(2, minmax(0, 1fr))", self.workbench_css.split("@media (max-width: 960px)", 2)[-1])
        self.assertIn("minmax(0, 1fr)", self.workbench_css.split("@media (max-width: 620px)", 2)[-1])

        # 2. 4 个图例 DOM (.legend-sales / .legend-gross / .legend-net / .legend-ad) 与深色 --finance-color-sales 覆写
        index_dom = _parse_html("index.html")
        legend_classes = {
            cls
            for node in index_dom.elements
            for cls in node["attrs"].get("class", "").split()
            if cls.startswith("legend-")
        }
        for cls in ("legend-sales", "legend-gross", "legend-net", "legend-ad"):
            self.assertIn(cls, legend_classes, f"Missing .{cls} legend DOM in index.html")
            self.assertIn(f".{cls}", self.workbench_css, f"Missing .{cls} selector in workbench.css")

        dark_finance_match = re.search(
            r'\[data-theme="dark"\][^{]*\{([^}]*--finance-color-sales[^}]*)\}',
            self.workbench_css,
            re.DOTALL,
        )
        self.assertIsNotNone(dark_finance_match, "Missing dark theme --finance-color-sales override in workbench.css")
        for var_name in ("--finance-color-sales", "--finance-color-sales-fill", "--finance-color-sales-stroke"):
            self.assertIn(var_name, dark_finance_match.group(1))

        # 3. 全局 th / th.num-cell / td.num-cell 与 .selection-table-wrap 表头 nowrap + tabular-nums
        global_th = re.search(r"(?:^|\n)th\s*\{([^}]+)\}", self.workbench_css)
        self.assertIsNotNone(global_th, "Missing global th rule in workbench.css")
        self.assertIn("white-space: nowrap", global_th.group(1))
        self.assertIn("font-variant-numeric: tabular-nums", global_th.group(1))

        num_cell = re.search(r"(?:^|\n)th\.num-cell,\s*td\.num-cell\s*\{([^}]+)\}", self.workbench_css)
        self.assertIsNotNone(num_cell, "Missing th.num-cell, td.num-cell rule in workbench.css")
        for prop in ("text-align: right", "font-variant-numeric: tabular-nums", "white-space: nowrap"):
            self.assertIn(prop, num_cell.group(1))

        sel_th = re.search(r"\.selection-table-wrap th\s*\{([^}]+)\}", self.selection_css)
        self.assertIsNotNone(sel_th, "Missing .selection-table-wrap th in selection-workbench.css")
        self.assertIn("white-space: nowrap", sel_th.group(1))
        sel_num = re.search(r"\.selection-table-wrap th\.num-cell,\s*\.selection-table-wrap td\.num-cell\s*\{([^}]+)\}", self.selection_css)
        self.assertIsNotNone(sel_num, "Missing .selection-table-wrap num-cell rule in selection-workbench.css")
        self.assertIn("font-variant-numeric: tabular-nums", sel_num.group(1))
        self.assertIn("white-space: nowrap", sel_num.group(1))

        # 4. 会话悬停图标按钮 aria-label 与 padding-inline-end: 64px
        self.assertIn('rename.setAttribute("aria-label"', self.app_js)
        self.assertIn('remove.setAttribute("aria-label"', self.app_js)
        self.assertIn("padding-inline-end: 64px;", self.workbench_css)
        self.assertGreaterEqual(self.workbench_css.count("padding-inline-end: 64px;"), 2)

        # 5. calculator.py 空数据与缺失字段商业化文案（无用户可见“返回 None”）
        empty_res = calculate_finance_metrics([])
        self.assertFalse(empty_res["is_complete"])
        empty_notice = empty_res["missing_notice"] or ""
        self.assertIn("没有已导入的经营/财务数据", empty_notice)
        self.assertNotIn("None", empty_notice)

        missing_res = calculate_finance_metrics([
            SimpleNamespace(
                sales=Decimal("500.00"),
                product_cost=Decimal("200.00"),
                ad_spend=None,
                platform_fee=Decimal("25.00"),
                logistics_fee=Decimal("30.00"),
                refund_amount=None,
            )
        ])
        self.assertFalse(missing_res["is_complete"])
        missing_notice = missing_res["missing_notice"] or ""
        self.assertIn("严禁按 0 估算", missing_notice)
        self.assertIn("(ad_spend)", missing_notice)
        self.assertIn("(refund_amount)", missing_notice)
        self.assertNotIn("返回 None", missing_notice)
        self.assertNotIn("返回None", missing_notice)

        calc_src = (ROOT / "app" / "metrics" / "calculator.py").read_text(encoding="utf-8")
        tree = ast.parse(calc_src)
        docstring_nodes: set[ast.AST] = set()
        for parent in ast.walk(tree):
            if isinstance(parent, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if (
                    parent.body
                    and isinstance(parent.body[0], ast.Expr)
                    and isinstance(parent.body[0].value, ast.Constant)
                    and isinstance(parent.body[0].value.value, str)
                ):
                    docstring_nodes.add(parent.body[0].value)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in docstring_nodes:
                self.assertNotIn("返回 None", node.value, f"Developer jargon found in calculator.py string: {node.value}")
                self.assertNotIn("返回None", node.value, f"Developer jargon found in calculator.py string: {node.value}")
                self.assertNotIn("已返回 None", node.value, f"Developer jargon found in calculator.py string: {node.value}")

    def test_all_pages_xss_versions_and_responsive_breakpoints(self) -> None:
        # 1. 全部页面与静态 JS/CSS 零 XSS 违规
        for html_name in ("login.html", "index.html", "rag.html"):
            content = (STATIC_DIR / html_name).read_text(encoding="utf-8")
            inspector = _parse_html(html_name)
            for node in inspector.elements:
                for attr_name in node["attrs"]:
                    self.assertFalse(
                        attr_name.startswith("on"),
                        f"Inline event handler {attr_name} forbidden in {html_name}",
                    )
            for forbidden in ("eval(", "new Function(", "document.write(", "insertAdjacentHTML("):
                self.assertNotIn(forbidden, content, f"{forbidden} forbidden in {html_name}")
            self.assertNotRegex(content, r"\.innerHTML\s*[+]?=", f"innerHTML forbidden in {html_name}")

        css_assets = {
            "theme.css": self.theme_css,
            "styles.css": self.styles_css,
            "workbench.css": self.workbench_css,
            "selection-workbench.css": self.selection_css,
            "rag.css": self.rag_css,
        }
        for css_name, css_text in css_assets.items():
            lowered = css_text.lower()
            self.assertNotIn("expression(", lowered, f"CSS expression() forbidden in {css_name}")
            self.assertNotIn("javascript:", lowered, f"javascript: URL forbidden in {css_name}")

        js_assets = {
            "app.js": self.app_js,
            "ui.js": self.ui_js,
            "auth-check.js": self.auth_check_js,
            "mcp-settings.js": self.mcp_settings_js,
            "selection-workbench.js": self.selection_js,
            "rag.js": self.rag_js,
        }
        for js_name, js_text in js_assets.items():
            for forbidden in ("eval(", "new Function(", "document.write(", "insertAdjacentHTML("):
                self.assertNotIn(forbidden, js_text, f"{forbidden} forbidden in {js_name}")
            self.assertNotRegex(js_text, r"\.innerHTML\s*\+=", f"innerHTML += forbidden in {js_name}")
            assignments = re.findall(r"\.innerHTML\s*=\s*([^;\n]+)", js_text)
            if js_name == "app.js":
                for expr in assignments:
                    clean = expr.strip()
                    self.assertTrue(
                        clean == "entry.rendered" or clean.startswith("markdownToHtml("),
                        f"Unsafe innerHTML in app.js: {clean}",
                    )
            elif js_name == "ui.js":
                for expr in assignments:
                    self.assertTrue(
                        expr.strip().startswith("markdownToHtml("),
                        f"Unsafe innerHTML in ui.js: {expr}",
                    )
            else:
                self.assertEqual(assignments, [], f"innerHTML assignment forbidden in {js_name}")

        # 2. 静态资源 ?v= 版本一致性与引用存在性
        self.assertIn("/static/selection-workbench.css?v=5", self.index_html)
        self.assertIn("/static/workbench.css?v=18", self.index_html)
        self.assertIn("/static/app.js?v=21", self.index_html)
        self.assertIn("./selection-workbench.js?v=4", self.app_js)
        self.assertIn("./mcp-settings.js?v=3", self.app_js)
        self.assertIn("/static/rag.css?v=5", self.rag_html)
        self.assertIn("/static/rag.js?v=5", self.rag_html)

        for html_name in ("login.html", "index.html", "rag.html"):
            inspector = _parse_html(html_name)
            for ref in inspector.static_refs:
                rel = ref.removeprefix("/static/").split("?", 1)[0].split("#", 1)[0]
                self.assertTrue((STATIC_DIR / rel).is_file(), f"Missing static file {rel} referenced in {html_name}")

        # 3. 全站响应式断点（1120/960/900/768/760/620/480px）与防水平溢出约束
        self.assertIn("@media (max-width: 1120px)", self.selection_css)
        self.assertIn("@media (max-width: 960px)", self.workbench_css)
        self.assertIn("@media (max-width: 960px)", self.styles_css)
        self.assertIn("@media (max-width: 900px)", self.login_html)
        self.assertIn("@media (max-width: 768px)", self.rag_css)
        self.assertIn("@media (max-width: 760px)", self.workbench_css)
        self.assertIn("@media (max-width: 760px)", self.selection_css)
        self.assertIn("@media (max-width: 620px)", self.workbench_css)
        self.assertIn("@media (max-width: 480px)", self.selection_css)

        for overflow_guard_css in (self.styles_css, self.workbench_css, self.selection_css, self.rag_css):
            self.assertIn("min-width: 0", overflow_guard_css)

        for scroll_pattern, target_css, label in (
            (r"\.table-wrap\s*\{[^}]*overflow-x:\s*auto", self.workbench_css, ".table-wrap in workbench.css"),
            (r"\.selection-table-wrap\s*\{[^}]*overflow-x:\s*auto", self.selection_css, ".selection-table-wrap in selection-workbench.css"),
            (r"\.chat-table-scroll\s*\{[^}]*overflow-x:\s*auto", self.workbench_css, ".chat-table-scroll in workbench.css"),
            (r"\.chat-table-scroll\s*\{[^}]*overflow-x:\s*auto", self.rag_css, ".chat-table-scroll in rag.css"),
        ):
            self.assertRegex(target_css, scroll_pattern, f"Missing horizontal overflow guard for {label}")


if __name__ == "__main__":
    unittest.main()

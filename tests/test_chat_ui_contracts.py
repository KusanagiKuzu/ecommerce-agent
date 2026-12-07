from __future__ import annotations

import json
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

from app.agents.chat_graph import _extract_tool_trace_meta

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "app" / "static"


class _DomInspector(HTMLParser):
    """Lightweight HTML parser to inspect elements, nesting, and attributes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[dict[str, object]] = []
        self.elements: list[dict[str, object]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        ancestors = [item["attrs"] for item in self.stack]
        node = {"tag": tag.lower(), "attrs": attr_map, "ancestors": ancestors}
        self.elements.append(node)
        self.stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        for idx in range(len(self.stack) - 1, -1, -1):
            if self.stack[idx]["tag"] == lower:
                del self.stack[idx:]
                break


def _parse_html(path: Path) -> _DomInspector:
    parser = _DomInspector()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser


def _find_by_id(inspector: _DomInspector, element_id: str) -> dict[str, object] | None:
    for node in inspector.elements:
        if node["attrs"].get("id") == element_id:
            return node
    return None


class ChatUiContractsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        self.ui_js = (STATIC_DIR / "ui.js").read_text(encoding="utf-8")
        self.app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        self.workbench_css = (STATIC_DIR / "workbench.css").read_text(encoding="utf-8")
        self.dom = _parse_html(STATIC_DIR / "index.html")

    def test_index_html_preserves_core_hooks_and_adds_new_controls(self) -> None:
        required_ids = [
            "chat",
            "chat-messages",
            "chat-form",
            "chat-input",
            "chat-send",
            "chat-status",
            "chat-mcp-status",
            "chat-research",
            "chat-watch",
            "chat-history-toggle",
            "chat-history-drawer",
            "chat-history-close",
            "chat-history-backdrop",
            "chat-new-session",
            "chat-session-list",
            "chat-history-refresh",
            "chat-session-search",
            "chat-welcome-template",
            "chat-export-md",
            "chat-print-btn",
        ]
        for element_id in required_ids:
            self.assertIsNotNone(_find_by_id(self.dom, element_id), f"Missing #{element_id}")

        search_node = _find_by_id(self.dom, "chat-session-search")
        self.assertIsNotNone(search_node)
        self.assertTrue(
            any(anc.get("id") == "chat-history-drawer" for anc in search_node["ancestors"]),
            "#chat-session-search must live inside #chat-history-drawer",
        )

        # Verify L7-10 assets remain intact and cache-busting query versions incremented
        self.assertIn('<script src="/static/auth-check.js"></script>', self.index_html)
        self.assertIn('<link rel="stylesheet" href="/static/theme.css" />', self.index_html)
        self.assertRegex(self.index_html, r'/static/workbench\.css\?v=(?:1[2-9]|[2-9]\d|\d{3,})')
        self.assertRegex(self.index_html, r'/static/app\.js\?v=(?:1[6-9]|[2-9]\d|\d{3,})')

        # Verify #chat-welcome-template contains .chat-welcome and >= 4 [data-question] cards
        welcome_nodes = [
            node
            for node in self.dom.elements
            if any(anc.get("id") == "chat-welcome-template" for anc in node["ancestors"])
        ]
        self.assertTrue(
            any("chat-welcome" in node["attrs"].get("class", "").split() for node in welcome_nodes),
            "#chat-welcome-template must contain .chat-welcome",
        )
        question_cards = [node for node in welcome_nodes if node["attrs"].get("data-question")]
        self.assertGreaterEqual(len(question_cards), 4)
        combined_questions = " ".join(node["attrs"]["data-question"] for node in question_cards)
        for keyword in ("大盘", "ROI", "竞品", "异常"):
            self.assertIn(keyword, combined_questions)

    def test_ui_js_chat_request_supports_abort_signal(self) -> None:
        self.assertRegex(
            self.ui_js,
            r"export\s+async\s+function\s+chatRequest\s*\(\s*data\s*,\s*onEvent\s*,\s*options\s*=\s*\{\}\s*\)",
        )
        self.assertIn("signal", self.ui_js)
        self.assertIn("fetchOptions.signal = signal", self.ui_js)
        self.assertIn('error?.name === "AbortError"', self.ui_js)
        self.assertIn('error.name = "AbortError"', self.ui_js)
        self.assertIn("export function markdownToHtml", self.ui_js)

    def test_app_js_streaming_stop_and_turn_action_contracts(self) -> None:
        # Must not wire #chat-form through blocking ui.submit()
        self.assertNotRegex(self.app_js, r'submit\s*\(\s*\$\(\s*["\']#chat-form["\']\s*\)')
        self.assertIn("new AbortController()", self.app_js)
        self.assertIn("abortController.signal", self.app_js)
        self.assertIn("activeChatAbort.abort()", self.app_js)
        self.assertRegex(
            self.app_js,
            r"async\s+function\s+switchConversation\s*\([^)]*\)\s*\{\s*if\s*\(\s*activeChatAbort\s*\)\s*\{[^}]*activeChatAbort\.abort\(\)",
        )
        self.assertNotIn("activeChatAbort && conversation !== id", self.app_js)
        self.assertIn("停止生成", self.app_js)
        self.assertIn("已停止生成", self.app_js)
        self.assertIn("markdownToHtml(", self.app_js)

        # Turn action bar endpoints & payload contracts
        self.assertIn("DELETE", self.app_js)
        self.assertIn("/chat/messages/${userMessageId}", self.app_js)
        self.assertIn("/chat/sessions/${conversation}/truncate", self.app_js)
        self.assertIn("inclusive: true", self.app_js)
        self.assertIn("撤回", self.app_js)
        self.assertIn("编辑重发", self.app_js)
        self.assertIn("重新生成", self.app_js)
        self.assertIn("复制 Markdown", self.app_js)
        self.assertIn("导出结论 (.md)", self.app_js)
        self.assertIn("已复制", self.app_js)
        self.assertIn("navigator.clipboard.writeText", self.app_js)
        self.assertIn('document.execCommand("copy")', self.app_js)
        self.assertIn("/chat/sessions/${encodeURIComponent(conversation)}/export", self.app_js)
        self.assertIn("buildChatTurnMarkdown", self.app_js)

        # Session sidebar search & rename contracts
        self.assertIn("/chat/sessions?q=${encodeURIComponent(", self.app_js)
        self.assertIn('"/chat/sessions"', self.app_js)
        self.assertIn("/chat/sessions/${item.id}", self.app_js)
        self.assertIn('"PATCH"', self.app_js)
        self.assertIn("chat-session-item", self.app_js)
        self.assertIn("chat-session-delete", self.app_js)
        self.assertIn("chat-session-rename", self.app_js)

        # Tool execution trace card & non-fabricated missing details
        self.assertIn("工具执行轨迹", self.app_js)
        self.assertIn("无积分/缓存详情", self.app_js)
        self.assertIn("cache_hit", self.app_js)
        self.assertIn("credits_used", self.app_js)
        self.assertIn("tool_start", self.app_js)
        self.assertIn("tool_end", self.app_js)

    def test_workbench_css_contains_new_chat_control_styles(self) -> None:
        for selector in (
            ".chat-send-btn.is-stop",
            ".chat-message-actions",
            ".chat-inline-edit",
            ".chat-tool-trace",
            ".quick-question-card",
            "#chat-session-search",
            ".chat-session-rename",
        ):
            self.assertIn(selector, self.workbench_css)

    def test_static_assets_avoid_unsafe_xss_patterns(self) -> None:
        for filename, content in (("app.js", self.app_js), ("ui.js", self.ui_js)):
            self.assertNotIn("eval(", content, f"eval() forbidden in {filename}")
            self.assertNotIn("new Function(", content, f"new Function() forbidden in {filename}")
            self.assertNotIn("document.write(", content, f"document.write() forbidden in {filename}")
            self.assertNotIn("insertAdjacentHTML(", content, f"insertAdjacentHTML() forbidden in {filename}")
            self.assertNotRegex(content, r"\.innerHTML\s*\+=", f"innerHTML += forbidden in {filename}")

        app_inner_html = re.findall(r"\.innerHTML\s*=\s*([^;\n]+)", self.app_js)
        self.assertTrue(app_inner_html)
        for expr in app_inner_html:
            self.assertTrue(
                expr.strip() == "entry.rendered" or expr.strip().startswith("markdownToHtml("),
                f"Unsafe innerHTML assignment in app.js: {expr}",
            )

        ui_inner_html = re.findall(r"\.innerHTML\s*=\s*([^;\n]+)", self.ui_js)
        self.assertTrue(ui_inner_html)
        for expr in ui_inner_html:
            self.assertTrue(
                expr.strip().startswith("markdownToHtml("),
                f"Unsafe innerHTML assignment in ui.js: {expr}",
            )

        for node in self.dom.elements:
            for attr_name in node["attrs"]:
                self.assertFalse(
                    attr_name.startswith("on"),
                    f"Inline event handler attribute forbidden: {attr_name}",
                )

    def test_extract_tool_trace_meta_forwards_optional_fields_without_fabrication(self) -> None:
        large_payload = json.dumps(
            {
                "padding": "x" * 1500,
                "cache_hit": True,
                "credits_used": 0,
            }
        )
        self.assertEqual(
            _extract_tool_trace_meta(large_payload),
            {"cache_hit": True, "credits_used": 0},
        )
        self.assertEqual(_extract_tool_trace_meta('{"items": [1, 2]}'), {})
        self.assertEqual(_extract_tool_trace_meta("not-json"), {})
        self.assertEqual(_extract_tool_trace_meta(None), {})
        # Boolean credits_used must not be treated as numeric 0/1
        self.assertEqual(
            _extract_tool_trace_meta('{"cache_hit": "yes", "credits_used": true}'),
            {},
        )

    def test_p3_s3_icons_and_welcome_grid_contracts(self) -> None:
        icons_svg = (STATIC_DIR / "icons.svg").read_text(encoding="utf-8")
        defined_symbols = set(re.findall(r'<symbol\s+id="([^"]+)"', icons_svg))
        self.assertIn("edit", defined_symbols)
        self.assertIn("trash", defined_symbols)
        self.assertIn('<symbol id="edit" viewBox="0 0 24 24">', icons_svg)

        self.assertIn("/static/workbench.css?v=19", self.index_html)
        self.assertIn("/static/app.js?v=22", self.index_html)

        welcome_nodes = [
            node
            for node in self.dom.elements
            if any(anc.get("id") == "chat-welcome-template" for anc in node["ancestors"])
        ]
        self.assertTrue(
            any("chat-welcome-subtitle" in node["attrs"].get("class", "").split() for node in welcome_nodes),
            "#chat-welcome-template must include .chat-welcome-subtitle",
        )
        cards = [
            node
            for node in welcome_nodes
            if "quick-question-card" in node["attrs"].get("class", "").split()
        ]
        self.assertEqual(len(cards), 6)
        combined_questions = " ".join(node["attrs"].get("data-question", "") for node in cards)
        for keyword in ("大盘", "ROI", "竞品", "异常"):
            self.assertIn(keyword, combined_questions)

        badges = [
            node
            for node in welcome_nodes
            if "quick-question-badge" in node["attrs"].get("class", "").split()
        ]
        self.assertEqual(len(badges), 6)

        welcome_uses = [
            node["attrs"].get("href", "")
            for node in welcome_nodes
            if node["tag"] == "use" and "icons.svg#" in node["attrs"].get("href", "")
        ]
        self.assertGreaterEqual(len(welcome_uses), 7)
        for href in welcome_uses:
            symbol_id = href.split("icons.svg#", 1)[1]
            self.assertIn(symbol_id, defined_symbols, f"Missing symbol #{symbol_id} in icons.svg")

    def test_p3_s3_session_compact_icon_actions_and_immersive_css_contracts(self) -> None:
        self.assertIn('createSvgUseIcon("edit", 14)', self.app_js)
        self.assertIn('createSvgUseIcon("trash", 14)', self.app_js)
        self.assertIn('"ghost-button chat-session-rename"', self.app_js)
        self.assertIn('"ghost-button chat-session-delete"', self.app_js)
        self.assertIn('rename.setAttribute("title",', self.app_js)
        self.assertIn('remove.setAttribute("title",', self.app_js)
        self.assertIn('item.setAttribute("aria-pressed", String(active))', self.app_js)
        self.assertIn('.closest(".chat-session-row")?.classList.toggle("is-active", active)', self.app_js)

        for selector_or_rule in (
            "grid-template-columns: repeat(3, minmax(0, 1fr));",
            "grid-template-columns: repeat(2, minmax(0, 1fr));",
            "grid-template-columns: minmax(0, 1fr);",
            ".chat-session-row:hover .chat-session-row-actions",
            ".chat-session-row:focus-within .chat-session-row-actions",
            ".chat-session-row.is-active .chat-session-row-actions",
            "@media (hover: none)",
            "opacity: 0;",
            "pointer-events: none;",
            ".chat-session-meta",
            ".chat-messages > .chat-message",
            "margin-inline: auto;",
            "border-radius: 18px;",
            "border-radius: 999px;",
            ".chat-tool-trace[open]",
            ".chat-send-btn.is-stop",
            ".chat-message-actions",
            ".chat-inline-edit",
            "#chat-session-search",
        ):
            self.assertIn(selector_or_rule, self.workbench_css)

        panel_match = re.search(r"(?:^|\n)\.chat-panel\s*\{([^}]+)\}", self.workbench_css)
        self.assertIsNotNone(panel_match, "Missing .chat-panel rule in workbench.css")
        panel_block = panel_match.group(1)
        self.assertIn("border: 0;", panel_block)
        self.assertIn("background: transparent;", panel_block)
        self.assertIn("box-shadow: none;", panel_block)

        # Specificity guards against .ghost-button:hover:not(:disabled) & button:hover:not(:disabled)
        for specificity_selector in (
            ".chat-session-row-actions .chat-session-rename:hover:not(:disabled)",
            ".chat-session-row-actions .chat-session-delete:hover:not(:disabled)",
            "button.chat-session-item:hover:not(:disabled)",
            "button.quick-question-card:hover:not(:disabled)",
            ".quick-question-copy span",
        ):
            self.assertIn(specificity_selector, self.workbench_css)
        self.assertNotRegex(self.workbench_css, r"\.quick-question-card\s+span\s*\{")

    def test_p3_s7_background_streaming_resume_and_explicit_stop_contracts(self) -> None:
        self.assertRegex(
            self.ui_js,
            r"export\s+async\s+function\s+streamChatSession\s*\(\s*conversationId\s*,\s*onEvent\s*,\s*options\s*=\s*\{\}\s*\)",
        )
        self.assertIn("/chat/sessions/${encodeURIComponent(conversationId)}/stream", self.ui_js)
        self.assertIn("already_completed", self.ui_js)
        self.assertIn("stopped", self.ui_js)

        self.assertIn("streamChatSession", self.app_js)
        self.assertIn("resumeStreamingSession", self.app_js)
        self.assertIn("/chat/sessions/${encodeURIComponent(id)}/status", self.app_js)
        self.assertIn("/chat/sessions/${encodeURIComponent(targetConversation)}/stop", self.app_js)
        self.assertIn("chat-session-running", self.app_js)
        self.assertIn("生成中", self.app_js)
        self.assertIn("includeUser: false", self.app_js)

        # switchConversation must only abort frontend stream, never call /stop
        switch_match = re.search(
            r"async\s+function\s+switchConversation\s*\([^)]*\)\s*\{([\s\S]*?)\n\}",
            self.app_js,
        )
        self.assertIsNotNone(switch_match, "Missing switchConversation in app.js")
        self.assertNotIn("/stop", switch_match.group(1))

        self.assertIn(".chat-session-running", self.workbench_css)
        self.assertIn("@keyframes chat-running-pulse", self.workbench_css)


if __name__ == "__main__":
    unittest.main()

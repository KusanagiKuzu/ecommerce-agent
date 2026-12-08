"""React assistant contracts. HTTP behavior is exercised in test_chat_management."""
import json
import unittest
from pathlib import Path

from app.agents.chat_graph import _extract_tool_trace_meta

SRC = Path(__file__).resolve().parents[1] / "frontend" / "src"


class ChatUiContractsTests(unittest.TestCase):
    page = (SRC / "pages/AssistantPage.tsx").read_text(encoding="utf-8")
    api = (SRC / "api/aiWorkspace.ts").read_text(encoding="utf-8")

    def test_session_controls(self):
        for method in ("searchSessions", "renameSession", "deleteSession", "getHistory"):
            self.assertIn("aiWorkspaceApi." + method, self.page)

    def test_stream_abort_and_auth(self):
        for token in ("AbortSignal", "text/event-stream", "getReader()", "signal,", "Authorization"):
            self.assertIn(token, self.api)
        self.assertIn("controller.signal", self.page)

    def test_stop_backend_task_and_cancel_reader(self):
        self.assertIn("abortRef.current?.abort()", self.page)
        self.assertIn("aiWorkspaceApi.stopSession", self.page)
        self.assertIn("/stop", self.api)

    def test_turn_controls(self):
        for token in ("handleEditAndResend", "handleRegenerate", "withdrawMessage", "truncateSession"):
            self.assertIn(token, self.page)

    def test_export_and_print(self):
        self.assertIn("exportSessionMarkdown", self.page)
        self.assertIn("window.print()", self.page)

    def test_composer_context_and_welcome(self):
        for token in ("sendMessage(prompt)", "report_date", "watch_id", "materials", "shiftKey"):
            self.assertIn(token, self.page)

    def test_responsive_history_and_controls(self):
        for token in ("lg:flex", "railOpen", "aria-label", "cursor-col-resize"):
            self.assertIn(token, self.page)

    def test_markdown_and_tables(self):
        renderer = (SRC / "components/chat/MarkdownContent.tsx").read_text(encoding="utf-8")
        self.assertIn("remarkGfm", renderer)
        self.assertIn("overflow-x-auto", renderer)
        self.assertIn("MarkdownContent", self.page)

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

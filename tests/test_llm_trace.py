"""只用本地 HTTP 替身验证真实客户端的观测边界。"""
import asyncio
import json
import unittest
from unittest.mock import Mock, patch

import httpx
from httpx import AsyncClient

from app.agents.llm import DeepSeekLLMClient, ModelError, trace_emit, trace_stage


class TraceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.events = []
        self.addCleanup(trace_emit.reset, trace_emit.set(self.events.append))
        self.client = DeepSeekLLMClient(api_key="private-key", http_client=Mock())

    def pair(self, status):
        start, end = self.events
        self.assertEqual((start["type"], end["type"]), ("model_start", "model_end"))
        self.assertEqual(start["call_id"], end["call_id"])
        self.assertEqual(start["model"], self.client.model)
        self.assertEqual(end["status"], status)
        self.assertGreaterEqual(end["elapsed_ms"], 0)
        self.assertNotIn("private", str(self.events))
        return end

    async def test_generate_in_worker_filters_fields_and_pairs_events(self):
        self.addCleanup(trace_stage.reset, trace_stage.set("调查规划"))
        self.client.http_client.post.return_value.json.return_value = {
            "choices": [{"message": {"content": "private-answer", "reasoning_content": "private-reasoning"}}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 4, "total_tokens": 4, "other": "private-data"},
        }
        answer = await asyncio.to_thread(self.client.generate, "private-system", "private-business")
        self.assertEqual(answer, "private-answer")
        end = self.pair("success")
        self.assertEqual(end["stage"], "调查规划")
        self.assertEqual((end["prompt_tokens"], end["completion_tokens"], end["total_tokens"]), (0, 4, 4))

    async def test_error_and_missing_key(self):
        with self.assertRaises(ModelError):
            DeepSeekLLMClient().complete([])
        self.assertFalse(self.events)
        self.client.http_client.post.side_effect = httpx.ConnectError("private-url")
        with self.assertRaises(ModelError):
            self.client.complete([])
        self.assertNotIn("total_tokens", self.pair("error"))

    def stream(self, *lines):
        def handle(request):
            self.request = json.loads(request.content)
            return httpx.Response(200, text="".join(f"data: {line}\n\n" for line in lines))

        client = AsyncClient(transport=httpx.MockTransport(handle))
        self.enterContext(patch("app.agents.llm.httpx.AsyncClient", return_value=client))
        return self.client.stream_messages([])

    async def test_usage_in_separate_empty_choices_chunk(self):
        stream = self.stream(
            '{"choices":[{"delta":{"content":"private-answer"}}]}',
            '{"choices":[],"usage":{"prompt_tokens":8,"completion_tokens":true,"total_tokens":-1}}',
            "[DONE]",
        )
        self.assertEqual([s async for s in stream], ["private-answer"])
        self.assertTrue(self.request["stream_options"]["include_usage"])
        end = self.pair("success")
        self.assertEqual(end["prompt_tokens"], 8)
        self.assertNotIn("completion_tokens", end)
        self.assertNotIn("total_tokens", end)

    async def test_stream_cancel_and_truncated_transport(self):
        snippet = '{"choices":[{"delta":{"content":"first"}}]}'
        stream = self.stream(snippet, "[DONE]")
        self.assertEqual(await anext(stream), "first")
        await stream.aclose()
        first = self.pair("cancelled")
        self.events.clear()
        with self.assertRaises(ModelError):
            async for _ in self.stream(snippet):
                pass
        self.assertNotEqual(self.pair("error")["call_id"], first["call_id"])

    async def test_not_enabled(self):
        self.addCleanup(trace_emit.reset, trace_emit.set(None))
        self.assertEqual([s async for s in self.stream("[DONE]")], [])
        self.assertNotIn("stream_options", self.request)
        self.assertFalse(self.events)

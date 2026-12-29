"""KlearData MCP 断网/握手超时不误拉黑能力缓存的独立回归测试。"""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.integrations import kleardata as kd
from app.integrations.mcp_client import McpError


class _FakeSessionCM:
    def __init__(self, *, fail_exc: Exception | None = None, session: object | None = None):
        self.fail_exc = fail_exc
        self.session = session or object()

    async def __aenter__(self):
        if self.fail_exc is not None:
            raise self.fail_exc
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        return False


class KlearDataOfflineCacheTests(unittest.TestCase):
    def setUp(self):
        kd._MARKET_RUN_CAPABILITY_CACHE.clear()

    def tearDown(self):
        kd._MARKET_RUN_CAPABILITY_CACHE.clear()

    def _make_provider(self):
        conn = SimpleNamespace(
            id=99,
            revision=1,
            name="KlearData",
            transport="streamable_http",
            endpoint="https://mcp.kleardata.example/mcp",
            command="",
            args_json="[]",
            api_key="",
            headers_json="{}",
            priority=1,
            enabled=True,
            market_source=True,
        )
        return kd.KlearData(conn)

    def test_handshake_timeout_does_not_blacklist_market_provider(self):
        provider = self._make_provider()
        with patch.object(provider.client, "session", return_value=_FakeSessionCM(fail_exc=TimeoutError("offline"))):
            with self.assertRaises(TimeoutError):
                asyncio.run(provider.run("search_products", {"query": "连衣裙"}, "k1"))
        # 临时断网/超时绝不能缓存为 False，确保恢复联网后立即生效。
        self.assertIsNone(provider._cached_supports_run())

        with patch.object(provider.client, "session", return_value=_FakeSessionCM(fail_exc=McpError("network down"))):
            with self.assertRaises(McpError):
                asyncio.run(provider.run("search_products", {"query": "连衣裙"}, "k2"))
        self.assertIsNone(provider._cached_supports_run())

    def test_missing_run_tool_is_still_cached_as_unsupported(self):
        provider = self._make_provider()
        fake_tools = [SimpleNamespace(name="ping", inputSchema={})]
        with patch.object(provider.client, "session", return_value=_FakeSessionCM()), \
             patch.object(kd, "listed_tools", new=AsyncMock(return_value=fake_tools)):
            with self.assertRaises(kd.ProviderError):
                asyncio.run(provider.run("search_products", {"query": "连衣裙"}, "k3"))
        self.assertIs(provider._cached_supports_run(), False)


if __name__ == "__main__":
    unittest.main()

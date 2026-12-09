from __future__ import annotations

import asyncio
import os
import unittest
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from app.agents.mcp_tools import StreamableHttpMCPClient
from app.env import Settings
from app.integrations.mcp_client import (
    McpClient,
    McpError,
    _http_client,
    create_mcp_http_client,
    get_mcp_connect_timeout,
    get_mcp_read_timeout,
    get_mcp_session_timeout,
    get_mcp_trust_env,
)


def _make_connection(transport: str = "streamable_http", *, headers=None, api_key: str = ""):
    return SimpleNamespace(
        transport=transport,
        endpoint="https://mcp.example.com/mcp",
        command="",
        args=[],
        env={},
        headers=headers or {},
        api_key=api_key,
    )


def _http_status_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://mcp.example.com/mcp")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError(
        f"HTTP {status_code}",
        request=request,
        response=response,
    )


def _clean_mcp_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in (
        "MCP_CONNECT_TIMEOUT",
        "MCP_READ_TIMEOUT",
        "MCP_SESSION_TIMEOUT",
        "MCP_TRUST_ENV",
    ):
        env.pop(key, None)
    return env


class _FakeClientSession:
    def __init__(self, *, init_effects=None, call_effects=None) -> None:
        self._init_effects = init_effects if init_effects is not None else []
        self._call_effects = call_effects if call_effects is not None else []
        self.initialize_calls = 0
        self.call_tool_calls = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def initialize(self):
        self.initialize_calls += 1
        if self._init_effects:
            effect = self._init_effects.pop(0)
            if isinstance(effect, BaseException):
                raise effect

    async def call_tool(self, name: str, arguments: dict):
        self.call_tool_calls += 1
        if self._call_effects:
            effect = self._call_effects.pop(0)
            if isinstance(effect, BaseException):
                raise effect
        return SimpleNamespace(isError=False, content=[], structuredContent={"ok": True})


class TestMcpClientRobustness(unittest.TestCase):
    def test_env_defaults_and_overrides(self):
        base_env = _clean_mcp_env()
        with patch.dict(os.environ, base_env, clear=True):
            self.assertEqual(get_mcp_connect_timeout(), 20.0)
            self.assertEqual(get_mcp_read_timeout(), 60.0)
            self.assertEqual(get_mcp_session_timeout(), 90.0)
            self.assertFalse(get_mcp_trust_env())
            with patch("app.env.load_env_file"):
                settings = Settings.from_env()
            self.assertEqual(settings.mcp_connect_timeout, 20.0)
            self.assertEqual(settings.mcp_read_timeout, 60.0)
            self.assertEqual(settings.mcp_session_timeout, 90.0)
            self.assertFalse(settings.mcp_trust_env)

        for bad in ("0", "-3", "abc", "", "nan", "inf"):
            with patch.dict(
                os.environ,
                {
                    **base_env,
                    "MCP_CONNECT_TIMEOUT": bad,
                    "MCP_READ_TIMEOUT": bad,
                    "MCP_SESSION_TIMEOUT": bad,
                },
                clear=True,
            ):
                self.assertEqual(get_mcp_connect_timeout(), 20.0)
                self.assertEqual(get_mcp_read_timeout(), 60.0)
                self.assertEqual(get_mcp_session_timeout(), 90.0)

        with patch.dict(
            os.environ,
            {
                **base_env,
                "MCP_CONNECT_TIMEOUT": "35.5",
                "MCP_READ_TIMEOUT": "120",
                "MCP_SESSION_TIMEOUT": "180",
                "MCP_TRUST_ENV": "true",
            },
            clear=True,
        ):
            self.assertEqual(get_mcp_connect_timeout(), 35.5)
            self.assertEqual(get_mcp_read_timeout(), 120.0)
            self.assertEqual(get_mcp_session_timeout(), 180.0)
            self.assertTrue(get_mcp_trust_env())
            with patch("app.env.load_env_file"):
                settings = Settings.from_env()
            self.assertEqual(settings.mcp_connect_timeout, 35.5)
            self.assertEqual(settings.mcp_read_timeout, 120.0)
            self.assertEqual(settings.mcp_session_timeout, 180.0)
            self.assertTrue(settings.mcp_trust_env)

        for truthy in ("1", "true", "TRUE", "yes", " on "):
            with patch.dict(os.environ, {**base_env, "MCP_TRUST_ENV": truthy}, clear=True):
                self.assertTrue(get_mcp_trust_env())

        for falsy in ("0", "false", "FALSE", "no", "off", "random", ""):
            with patch.dict(os.environ, {**base_env, "MCP_TRUST_ENV": falsy}, clear=True):
                self.assertFalse(get_mcp_trust_env())

    def test_http_client_applies_trust_env_and_timeouts(self):
        base_env = _clean_mcp_env()
        with patch.dict(os.environ, base_env, clear=True):
            client = _http_client()
            self.assertFalse(client._trust_env)
            self.assertEqual(client.timeout.connect, 20.0)
            self.assertEqual(client.timeout.read, 60.0)
            self.assertEqual(client.timeout.write, 20.0)
            self.assertEqual(client.timeout.pool, 20.0)

            partial_client = create_mcp_http_client(timeout=httpx.Timeout(None, read=120.0))
            self.assertEqual(partial_client.timeout.connect, 20.0)
            self.assertEqual(partial_client.timeout.read, 120.0)
            self.assertEqual(partial_client.timeout.write, 20.0)
            self.assertEqual(partial_client.timeout.pool, 20.0)

        with patch.dict(
            os.environ,
            {
                **base_env,
                "MCP_CONNECT_TIMEOUT": "15",
                "MCP_READ_TIMEOUT": "45",
                "MCP_TRUST_ENV": "1",
            },
            clear=True,
        ):
            client = _http_client()
            self.assertTrue(client._trust_env)
            self.assertEqual(client.timeout.connect, 15.0)
            self.assertEqual(client.timeout.read, 45.0)
            self.assertEqual(client.timeout.write, 15.0)
            self.assertEqual(client.timeout.pool, 15.0)

        captured_kwargs: list[dict] = []

        class _MockAsyncClient:
            def __init__(self, **kwargs):
                captured_kwargs.append(kwargs)

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, json=None, headers=None):
                req = httpx.Request("POST", url)
                return httpx.Response(200, request=req, json={"jsonrpc": "2.0", "id": 1, "result": {}})

        async def _run_post():
            raw_client = StreamableHttpMCPClient(url="https://mcp.example.com/mcp")
            await raw_client._post({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.httpx.AsyncClient", side_effect=_MockAsyncClient),
        ):
            asyncio.run(_run_post())

        self.assertEqual(len(captured_kwargs), 1)
        self.assertFalse(captured_kwargs[0]["trust_env"])
        self.assertEqual(captured_kwargs[0]["timeout"].connect, 20.0)
        self.assertEqual(captured_kwargs[0]["timeout"].read, 60.0)

    def test_session_coordinates_default_and_explicit_timeouts(self):
        base_env = _clean_mcp_env()
        recorded_sse_calls: list[dict] = []
        recorded_read_timeouts: list[timedelta] = []
        created_clients: list[httpx.AsyncClient] = []

        @asynccontextmanager
        async def fake_sse_client(url, headers=None, timeout=5, sse_read_timeout=300, httpx_client_factory=None):
            recorded_sse_calls.append({"timeout": timeout, "sse_read_timeout": sse_read_timeout})
            client = httpx_client_factory(
                headers=headers,
                timeout=httpx.Timeout(timeout, read=sse_read_timeout),
            )
            created_clients.append(client)
            yield (object(), object())

        def fake_client_session(reader, writer, read_timeout_seconds=None):
            recorded_read_timeouts.append(read_timeout_seconds)
            return _FakeClientSession()

        async def _run(explicit_timeout):
            conn = _make_connection(transport="sse")
            async with McpClient(conn).session(timeout=explicit_timeout):
                pass

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.sse_client", side_effect=fake_sse_client),
            patch("app.integrations.mcp_client.ClientSession", side_effect=fake_client_session),
        ):
            asyncio.run(_run(None))
            asyncio.run(_run(12))

        self.assertEqual(recorded_sse_calls[0], {"timeout": 20.0, "sse_read_timeout": 60.0})
        self.assertEqual(recorded_read_timeouts[0], timedelta(seconds=60.0))
        self.assertFalse(created_clients[0]._trust_env)
        self.assertEqual(created_clients[0].timeout.connect, 20.0)
        self.assertEqual(created_clients[0].timeout.read, 60.0)

        self.assertEqual(recorded_sse_calls[1], {"timeout": 12.0, "sse_read_timeout": 12.0})
        self.assertEqual(recorded_read_timeouts[1], timedelta(seconds=12.0))
        self.assertEqual(created_clients[1].timeout.connect, 12.0)
        self.assertEqual(created_clients[1].timeout.read, 12.0)

    def test_handshake_retries_once_on_connect_timeout_and_succeeds(self):
        base_env = _clean_mcp_env()
        attempts = {"count": 0}

        @asynccontextmanager
        async def fake_streamable_http_client(url, *, http_client=None, terminate_on_close=True):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise ExceptionGroup("connect group", [httpx.ConnectTimeout("connect timed out")])
            yield (object(), object(), lambda: None)

        async def _run():
            conn = _make_connection(transport="streamable_http")
            async with McpClient(conn).session() as session:
                return await session.call_tool("extract", {})

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.streamable_http_client", side_effect=fake_streamable_http_client),
            patch("app.integrations.mcp_client.ClientSession", side_effect=lambda r, w, **kw: _FakeClientSession()),
            patch("app.integrations.mcp_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            result = asyncio.run(_run())

        self.assertEqual(attempts["count"], 2)
        mock_sleep.assert_awaited_once_with(0.2)
        self.assertEqual(result.structuredContent, {"ok": True})

    def test_handshake_retries_once_on_read_timeout_during_initialize_and_succeeds(self):
        base_env = _clean_mcp_env()
        init_effects = [httpx.ReadTimeout("initialize read timed out")]
        sessions_created = {"count": 0}

        @asynccontextmanager
        async def fake_streamable_http_client(url, *, http_client=None, terminate_on_close=True):
            yield (object(), object(), lambda: None)

        def fake_client_session(reader, writer, **kwargs):
            sessions_created["count"] += 1
            return _FakeClientSession(init_effects=init_effects)

        async def _run():
            conn = _make_connection(transport="streamable_http")
            async with McpClient(conn).session() as session:
                return await session.call_tool("extract", {})

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.streamable_http_client", side_effect=fake_streamable_http_client),
            patch("app.integrations.mcp_client.ClientSession", side_effect=fake_client_session),
            patch("app.integrations.mcp_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            result = asyncio.run(_run())

        self.assertEqual(sessions_created["count"], 2)
        mock_sleep.assert_awaited_once_with(0.2)
        self.assertEqual(result.structuredContent, {"ok": True})

    def test_consecutive_connect_and_proxy_timeouts_diagnostic(self):
        base_env = _clean_mcp_env()

        @asynccontextmanager
        async def fake_connect_timeout(url, *, http_client=None, terminate_on_close=True):
            raise ExceptionGroup("connect failed", [httpx.ConnectTimeout("connect timed out")])
            yield  # pragma: no cover

        @asynccontextmanager
        async def fake_proxy_error(url, headers=None, timeout=5, sse_read_timeout=300, httpx_client_factory=None):
            try:
                raise httpx.ProxyError("proxy tunnel failed")
            except httpx.ProxyError as exc:
                raise RuntimeError("sse open failed") from exc
            yield  # pragma: no cover

        async def _run(transport: str):
            conn = _make_connection(transport=transport)
            async with McpClient(conn).session():
                pass

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.streamable_http_client", side_effect=fake_connect_timeout),
            patch("app.integrations.mcp_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            with self.assertRaises(McpError) as ctx:
                asyncio.run(_run("streamable_http"))

        err = ctx.exception
        mock_sleep.assert_awaited_once_with(0.2)
        self.assertEqual(err.error_code, "mcp_connect_timeout")
        self.assertEqual(err.stage, "connect")
        self.assertIsInstance(err.diagnostic, dict)
        self.assertEqual(err.diagnostic["retry_count"], 1)
        self.assertEqual(err.diagnostic["error_code"], "mcp_connect_timeout")
        self.assertIn("公网连通性", str(err))
        self.assertIn("MCP_TRUST_ENV=false", str(err))

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.sse_client", side_effect=fake_proxy_error),
            patch("app.integrations.mcp_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep_sse,
        ):
            with self.assertRaises(McpError) as proxy_ctx:
                asyncio.run(_run("sse"))

        proxy_err = proxy_ctx.exception
        mock_sleep_sse.assert_awaited_once_with(0.2)
        self.assertEqual(proxy_err.error_code, "mcp_connect_timeout")
        self.assertEqual(proxy_err.stage, "connect")
        self.assertEqual(proxy_err.diagnostic["retry_count"], 1)
        self.assertIn("ProxyError", proxy_err.diagnostic["exception_types"])
        self.assertIn("MCP_TRUST_ENV=false", str(proxy_err))

    def test_consecutive_read_and_session_timeouts_diagnostic(self):
        base_env = _clean_mcp_env()
        init_effects = [
            httpx.ReadTimeout("read timeout 1"),
            httpx.ReadTimeout("read timeout 2"),
        ]

        @asynccontextmanager
        async def fake_streamable_http_client(url, *, http_client=None, terminate_on_close=True):
            yield (object(), object(), lambda: None)

        async def _run_init_fail():
            conn = _make_connection(transport="streamable_http")
            async with McpClient(conn).session():
                pass

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.streamable_http_client", side_effect=fake_streamable_http_client),
            patch("app.integrations.mcp_client.ClientSession", side_effect=lambda r, w, **kw: _FakeClientSession(init_effects=init_effects)),
            patch("app.integrations.mcp_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            with self.assertRaises(McpError) as init_ctx:
                asyncio.run(_run_init_fail())

        init_err = init_ctx.exception
        mock_sleep.assert_awaited_once_with(0.2)
        self.assertEqual(init_err.error_code, "mcp_read_timeout")
        self.assertEqual(init_err.stage, "initialize")
        self.assertEqual(init_err.diagnostic["retry_count"], 1)
        self.assertIn("MCP_READ_TIMEOUT", str(init_err))
        self.assertIn("MCP_SESSION_TIMEOUT", str(init_err))

        async def _run_session_timeout():
            conn = _make_connection(transport="streamable_http")
            async with McpClient(conn).session() as session:
                await session.call_tool("extract", {})

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.streamable_http_client", side_effect=fake_streamable_http_client),
            patch(
                "app.integrations.mcp_client.ClientSession",
                side_effect=lambda r, w, **kw: _FakeClientSession(call_effects=[TimeoutError("query timeout")]),
            ),
            patch("app.integrations.mcp_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep_session,
        ):
            with self.assertRaises(McpError) as sess_ctx:
                asyncio.run(_run_session_timeout())

        sess_err = sess_ctx.exception
        mock_sleep_session.assert_not_called()
        self.assertEqual(sess_err.error_code, "mcp_read_timeout")
        self.assertEqual(sess_err.stage, "session")
        self.assertEqual(sess_err.diagnostic["retry_count"], 0)
        self.assertIn("MCP_READ_TIMEOUT", str(sess_err))
        self.assertIn("MCP_SESSION_TIMEOUT", str(sess_err))

    def test_http_401_403_errors_do_not_retry(self):
        base_env = _clean_mcp_env()

        for status_code, headers, expected_substr in (
            (401, {}, "填写服务签发的 Bearer 密钥"),
            (401, {"Authorization": "Bearer bad"}, "核对当前凭证"),
            (403, {"Authorization": "Bearer denied"}, "拒绝访问（HTTP 403）"),
        ):
            attempts = {"count": 0}

            @asynccontextmanager
            async def fake_streamable_http_client(url, *, http_client=None, terminate_on_close=True):
                attempts["count"] += 1
                raise ExceptionGroup("http status", [_http_status_error(status_code)])
                yield  # pragma: no cover

            async def _run():
                conn = _make_connection(transport="streamable_http", headers=headers)
                async with McpClient(conn).session():
                    pass

            with (
                patch.dict(os.environ, base_env, clear=True),
                patch("app.integrations.mcp_client.streamable_http_client", side_effect=fake_streamable_http_client),
                patch("app.integrations.mcp_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
            ):
                with self.assertRaises(McpError) as ctx:
                    asyncio.run(_run())

            err = ctx.exception
            self.assertEqual(attempts["count"], 1)
            mock_sleep.assert_not_called()
            self.assertEqual(err.error_code, f"mcp_http_{status_code}")
            self.assertEqual(err.diagnostic["http_status"], status_code)
            self.assertEqual(err.diagnostic["retry_count"], 0)
            self.assertIn(expected_substr, str(err))

    def test_exception_group_with_cancelled_context_retries_and_converts_to_mcp_error(self):
        """模拟 anyio TaskGroup 真实场景：内部协程被 CancelledError 取消后抛出带 __context__=CancelledError 的 ExceptionGroup([httpx.ConnectError])。"""
        base_env = _clean_mcp_env()
        attempts = {"count": 0}

        @asynccontextmanager
        async def fake_streamable_http_client(url, *, http_client=None, terminate_on_close=True):
            attempts["count"] += 1
            try:
                raise asyncio.CancelledError()
            except asyncio.CancelledError:
                raise ExceptionGroup(
                    "unhandled errors in a TaskGroup (1 sub-exception)",
                    [httpx.ConnectError("TLS handshake failed")],
                )
            yield  # pragma: no cover

        async def _run():
            conn = _make_connection(transport="streamable_http")
            async with McpClient(conn).session():
                pass

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.streamable_http_client", side_effect=fake_streamable_http_client),
            patch("app.integrations.mcp_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            with self.assertRaises(McpError) as ctx:
                asyncio.run(_run())

        self.assertEqual(attempts["count"], 2)
        mock_sleep.assert_awaited_once_with(0.2)
        self.assertEqual(ctx.exception.error_code, "mcp_connect_timeout")
        self.assertIn("ConnectError", ctx.exception.diagnostic["exception_types"])

    def test_pure_cancelled_error_still_propagates_without_retry(self):
        base_env = _clean_mcp_env()
        attempts = {"count": 0}

        @asynccontextmanager
        async def fake_cancelled_client(url, *, http_client=None, terminate_on_close=True):
            attempts["count"] += 1
            raise asyncio.CancelledError()
            yield  # pragma: no cover

        async def _run():
            conn = _make_connection(transport="streamable_http")
            async with McpClient(conn).session():
                pass

        with (
            patch.dict(os.environ, base_env, clear=True),
            patch("app.integrations.mcp_client.streamable_http_client", side_effect=fake_cancelled_client),
            patch("app.integrations.mcp_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
        ):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(_run())

        self.assertEqual(attempts["count"], 1)
        mock_sleep.assert_not_called()

    def test_mcp_error_backward_compatibility(self):
        err = McpError("普通错误")
        self.assertIsInstance(err, RuntimeError)
        self.assertEqual(str(err), "普通错误")
        self.assertIsNone(err.error_code)
        self.assertIsNone(err.stage)
        self.assertIsNone(err.diagnostic)


if __name__ == "__main__":
    unittest.main()

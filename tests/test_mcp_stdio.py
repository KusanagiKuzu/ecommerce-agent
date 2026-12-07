from __future__ import annotations

import asyncio
import ctypes
import json
import os
import sys
import tempfile
import textwrap
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from app.agents.mcp_tools import ChatTool, execute_chat_tool, load_chat_tools
from app.db.models import Base, McpConnection
from app.db.session import build_session_factory, ensure_sqlite_dev_schema
from app.integrations.mcp_client import (
    McpClient,
    McpError,
    ToolCall,
    ensure_stdio_tool_allowed,
    is_stdio_tool_allowed,
    listed_tools,
    tool_object,
)
from app.routes.settings import (
    McpSettings,
    call_tool,
    connection_payload,
    create_connection,
    save_connection,
    test_draft,
    test_saved,
    update_connection,
)

FAKE_STDIO_SERVER_SCRIPT = textwrap.dedent(
    """
    import json
    import os
    import sys
    import time

    pid_file = os.environ.get("FAKE_STDIO_PID_FILE", "")
    if pid_file:
        with open(pid_file, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))

    def send(obj):
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\\n")
        sys.stdout.flush()

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line)
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}
        if method == "initialize":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": params.get("protocolVersion") or "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "fake-asklear-local", "version": "0.1.0"},
                    },
                }
            )
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {
                                "name": "extract",
                                "description": "Extract page data",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "url": {"type": "string"},
                                        "sleep": {"type": "number"},
                                    },
                                },
                                "annotations": {"readOnlyHint": True},
                            },
                            {
                                "name": "observe",
                                "description": "Observe page state",
                                "inputSchema": {"type": "object", "properties": {}},
                            },
                            {
                                "name": "click",
                                "description": "Click an element",
                                "inputSchema": {"type": "object", "properties": {}},
                                "annotations": {"readOnlyHint": True},
                            },
                            {
                                "name": "read_page",
                                "description": "Server marked non-readonly",
                                "inputSchema": {"type": "object", "properties": {}},
                                "annotations": {"readOnlyHint": False},
                            },
                        ]
                    },
                }
            )
        elif method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            if name == "extract":
                delay = float(arguments.get("sleep") or 0)
                if delay > 0:
                    time.sleep(delay)
                payload = {
                    "ok": True,
                    "url": arguments.get("url", ""),
                    "env_seen": os.environ.get("FAKE_STDIO_ENV", ""),
                }
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [
                                {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
                            ]
                        },
                    }
                )
            else:
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"called:{name}"}]
                        },
                    }
                )
        elif req_id is not None:
            send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown method {method}"},
                }
            )
    """
).strip()


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(
                handle, ctypes.byref(exit_code)
            ):
                return False
            return exit_code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class TestMcpStdio(unittest.TestCase):
    def setUp(self):
        self.sessions = build_session_factory("sqlite:///:memory:")
        Base.metadata.create_all(self.sessions.kw["bind"])
        self._tmpdir = tempfile.TemporaryDirectory()
        self.server_script = os.path.join(self._tmpdir.name, "fake_stdio_mcp.py")
        with open(self.server_script, "w", encoding="utf-8") as fh:
            fh.write(FAKE_STDIO_SERVER_SCRIPT)

    def tearDown(self):
        self.sessions.kw["bind"].dispose()
        self._tmpdir.cleanup()

    def test_sqlite_migration_adds_stdio_columns_losslessly(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        CREATE TABLE mcp_connections (
                            id INTEGER PRIMARY KEY,
                            name VARCHAR(120) UNIQUE NOT NULL,
                            endpoint TEXT NOT NULL,
                            transport VARCHAR(24) NOT NULL,
                            api_key TEXT NOT NULL DEFAULT '',
                            headers JSON NOT NULL DEFAULT '{}',
                            enabled BOOLEAN NOT NULL DEFAULT 1,
                            market_source BOOLEAN NOT NULL DEFAULT 0,
                            watch_daily_credits INTEGER NOT NULL DEFAULT 0,
                            revision VARCHAR(32) NOT NULL
                        )
                        """
                    )
                )
                conn.execute(
                    text(
                        """
                        INSERT INTO mcp_connections (id, name, endpoint, transport, revision)
                        VALUES (1, 'legacy-http', 'https://example.com/mcp', 'streamable_http', 'rev1')
                        """
                    )
                )

            ensure_sqlite_dev_schema(engine)

            with engine.connect() as conn:
                cols = {
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(mcp_connections)")).all()
                }
                self.assertTrue({"command", "args", "env"}.issubset(cols))
                row = conn.execute(
                    text(
                        "SELECT name, endpoint, command, args, env FROM mcp_connections WHERE id = 1"
                    )
                ).one()
                self.assertEqual(row[0], "legacy-http")
                self.assertEqual(row[1], "https://example.com/mcp")
                self.assertEqual(row[2], "")
                self.assertEqual(row[3], "[]")
                self.assertEqual(row[4], "{}")
        finally:
            engine.dispose()

    def test_settings_validation_and_env_masking(self):
        # stdio 缺少 command 报错
        with self.assertRaises(ValidationError):
            McpSettings(name="local-missing-cmd", transport="stdio")

        # stdio command 含换行符报错
        with self.assertRaises(ValidationError):
            McpSettings(name="local-bad-cmd", transport="stdio", command="python\n-c")

        # streamable_http 缺少 endpoint 报错
        with self.assertRaises(ValidationError):
            McpSettings(name="http-missing-url", transport="streamable_http")

        # 合法 stdio 保存与 env 脱敏
        with self.sessions() as db:
            secret_val = "sk-super-secret-env-token-999"
            saved = save_connection(
                db,
                McpSettings(
                    name="asklear-local",
                    transport="stdio",
                    command=sys.executable,
                    args=["-u", self.server_script],
                    env={"SECRET_TOKEN": secret_val, "APP_ENV": "local"},
                ),
            )
            self.assertEqual(saved["transport"], "stdio")
            self.assertEqual(saved["command"], sys.executable)
            self.assertEqual(saved["args"], ["-u", self.server_script])
            self.assertTrue(saved["has_env"])
            self.assertEqual(saved["env_keys"], ["APP_ENV", "SECRET_TOKEN"])
            self.assertNotIn("env", saved)
            self.assertNotIn(secret_val, json.dumps(saved, ensure_ascii=False))

            row = db.get(McpConnection, saved["id"])
            rev_before = row.revision
            payload = connection_payload(row)
            self.assertNotIn("env", payload)
            self.assertNotIn(secret_val, json.dumps(payload, ensure_ascii=False))

            # 更新时不传 env 应保留原 env；修改 args 应递增 revision
            updated = save_connection(
                db,
                McpSettings(
                    name="asklear-local",
                    transport="stdio",
                    command=sys.executable,
                    args=[self.server_script],
                ),
                connection_id=saved["id"],
            )
            self.assertTrue(updated["has_env"])
            self.assertEqual(updated["env_keys"], ["APP_ENV", "SECRET_TOKEN"])
            db.refresh(row)
            self.assertNotEqual(row.revision, rev_before)
            self.assertEqual(row.env["SECRET_TOKEN"], secret_val)

    def test_stdio_client_lists_and_calls_readonly_tool(self):
        conn = SimpleNamespace(
            transport="stdio",
            endpoint="",
            command=sys.executable,
            args=["-u", self.server_script],
            env={"FAKE_STDIO_ENV": "offline-ok"},
            headers={},
            api_key="",
        )

        async def _run():
            async with McpClient(conn).session(timeout=10) as session:
                tools = await listed_tools(session)
                names = [t.name for t in tools]
                self.assertIn("extract", names)
                self.assertIn("observe", names)
                self.assertIn("click", names)
                result = await session.call_tool("extract", {"url": "https://item.example/1"})
                return tool_object(result)

        data = asyncio.run(_run())
        self.assertIsInstance(data, dict)
        self.assertTrue(data["ok"])
        self.assertEqual(data["url"], "https://item.example/1")
        self.assertEqual(data["env_seen"], "offline-ok")

    def test_stdio_readonly_whitelist_blocks_write_tools_and_returns_403(self):
        self.assertTrue(is_stdio_tool_allowed("extract"))
        self.assertTrue(is_stdio_tool_allowed("observe", read_only_hint=True))
        self.assertFalse(is_stdio_tool_allowed("extract", read_only_hint=False))
        self.assertFalse(is_stdio_tool_allowed("click", read_only_hint=True))

        for forbidden in ("click", "fill", "delete_all"):
            with self.assertRaises(McpError):
                ensure_stdio_tool_allowed(forbidden)

        with self.assertRaises(McpError):
            ensure_stdio_tool_allowed("extract", read_only_hint=False)

        with self.sessions() as db:
            saved = save_connection(
                db,
                McpSettings(
                    name="asklear-gate",
                    transport="stdio",
                    command=sys.executable,
                    args=["-u", self.server_script],
                ),
            )

            with patch("app.routes.settings.McpClient") as mock_client:
                with self.assertRaises(HTTPException) as ctx:
                    asyncio.run(
                        call_tool(
                            saved["id"],
                            ToolCall(tool="click", arguments={}),
                            db=db,
                            current_user=SimpleNamespace(role="admin"),
                        )
                    )
                self.assertEqual(ctx.exception.status_code, 403)
                mock_client.assert_not_called()

        # 验证 chat 工具加载与执行双重门禁
        tools, notices = asyncio.run(load_chat_tools(self.sessions))
        self.assertEqual(notices, [])
        loaded_names = {tool.name for tool in tools.values()}
        self.assertIn("extract", loaded_names)
        self.assertIn("observe", loaded_names)
        self.assertNotIn("click", loaded_names)

        with self.sessions() as db:
            row = db.get(McpConnection, saved["id"])
            forged_tool = ChatTool(
                connection_id=row.id,
                revision=row.revision,
                source=row.name,
                name="click",
                description="forged write tool",
                schema={"type": "object", "properties": {}},
                market_query=False,
                operation=None,
                directory=False,
                mapping=None,
                can_limit_credits=False,
            )
        with self.assertRaises(McpError):
            asyncio.run(execute_chat_tool(self.sessions, forged_tool, {}, "req-1"))

    def test_stdio_timeout_terminates_child_process(self):
        pid_file = os.path.join(self._tmpdir.name, "child.pid")
        conn = SimpleNamespace(
            transport="stdio",
            endpoint="",
            command=sys.executable,
            args=["-u", self.server_script],
            env={"FAKE_STDIO_PID_FILE": pid_file},
            headers={},
            api_key="",
        )

        async def _hang():
            async with McpClient(conn).session(timeout=1.0) as session:
                await session.call_tool("extract", {"sleep": 15})

        with self.assertRaises(McpError) as ctx:
            asyncio.run(_hang())
        self.assertIn("超时", str(ctx.exception))

        self.assertTrue(os.path.exists(pid_file), "fake stdio server should have recorded its PID")
        with open(pid_file, "r", encoding="utf-8") as fh:
            child_pid = int(fh.read().strip())

        deadline = time.monotonic() + 3.0
        while _is_pid_running(child_pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(
            _is_pid_running(child_pid),
            f"stdio subprocess PID {child_pid} should have exited after timeout",
        )

    def test_stdio_requires_admin_role(self):
        normal_user = SimpleNamespace(role="user")
        admin_user = SimpleNamespace(role="admin")
        stdio_body = McpSettings(
            name="asklear-admin-only",
            transport="stdio",
            command=sys.executable,
            args=[self.server_script],
        )
        http_body = McpSettings(
            name="http-normal-ok",
            transport="streamable_http",
            endpoint="https://example.com/mcp",
        )

        with self.sessions() as db:
            # 普通用户仍可配置 HTTP/SSE 连接（向后兼容）
            http_saved = create_connection(http_body, db=db, current_user=normal_user)
            self.assertEqual(http_saved["transport"], "streamable_http")

            # 普通用户创建/测试 stdio 返回 403
            with self.assertRaises(HTTPException) as ctx:
                create_connection(stdio_body, db=db, current_user=normal_user)
            self.assertEqual(ctx.exception.status_code, 403)

            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(test_draft(stdio_body, db=db, current_user=normal_user))
            self.assertEqual(ctx.exception.status_code, 403)

            # 管理员可创建 stdio 连接
            saved = create_connection(stdio_body, db=db, current_user=admin_user)

            # 普通用户修改/测试/调用已有 stdio 连接均返回 403
            with self.assertRaises(HTTPException) as ctx:
                update_connection(saved["id"], stdio_body, db=db, current_user=normal_user)
            self.assertEqual(ctx.exception.status_code, 403)

            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(test_saved(saved["id"], db=db, current_user=normal_user))
            self.assertEqual(ctx.exception.status_code, 403)

            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(
                    call_tool(
                        saved["id"],
                        ToolCall(tool="extract", arguments={}),
                        db=db,
                        current_user=normal_user,
                    )
                )
            self.assertEqual(ctx.exception.status_code, 403)

    def test_stdio_command_and_args_rce_protection_and_bounds(self):
        # 禁止 shell 解释器与不在白名单中的命令
        for bad_cmd in ("cmd", "cmd.exe", "sh", "bash", "powershell", "powershell.exe", "pwsh"):
            with self.assertRaises(ValidationError):
                McpSettings(name="bad-cmd", transport="stdio", command=bad_cmd)

        # 允许白名单命令及 Windows .exe/.cmd 后缀归一化
        for ok_cmd in ("npx.cmd", "python.exe", "asklear-local", "node.exe", "uvx"):
            cfg = McpSettings(name="ok-cmd", transport="stdio", command=ok_cmd)
            self.assertEqual(cfg.command, ok_cmd)

        # 禁止内联代码执行参数
        for bad_args in (
            ["-c", "import os"],
            ["-e", "process.exit(1)"],
            ["--eval", "1+1"],
            ["--eval=1+1"],
            ["/c", "whoami"],
            ["/k", "dir"],
        ):
            with self.assertRaises(ValidationError):
                McpSettings(
                    name="bad-args",
                    transport="stdio",
                    command="python",
                    args=bad_args,
                )

        # args 数量与长度越界拦截
        with self.assertRaises(ValidationError):
            McpSettings(
                name="too-many-args",
                transport="stdio",
                command="python",
                args=[f"a{i}" for i in range(33)],
            )
        with self.assertRaises(ValidationError):
            McpSettings(
                name="too-long-arg",
                transport="stdio",
                command="python",
                args=["x" * 513],
            )

        # env 数量、键名正则与值长度越界拦截
        with self.assertRaises(ValidationError):
            McpSettings(
                name="too-many-env",
                transport="stdio",
                command="python",
                env={f"KEY_{i}": "v" for i in range(33)},
            )
        for bad_key in ("1STARTS_WITH_DIGIT", "BAD-DASH", "A" * 129, ""):
            with self.assertRaises(ValidationError):
                McpSettings(
                    name="bad-env-key",
                    transport="stdio",
                    command="python",
                    env={bad_key: "ok"},
                )
        with self.assertRaises(ValidationError):
            McpSettings(
                name="too-long-env-val",
                transport="stdio",
                command="python",
                env={"VALID_KEY": "v" * 2049},
            )

    def test_call_tool_blocks_stdio_tool_with_readonly_hint_false(self):
        admin_user = SimpleNamespace(role="admin")
        with self.sessions() as db:
            saved = create_connection(
                McpSettings(
                    name="asklear-hint-check",
                    transport="stdio",
                    command=sys.executable,
                    args=[self.server_script],
                ),
                db=db,
                current_user=admin_user,
            )

            # read_page 在白名单内，但服务端声明 annotations.readOnlyHint=False，应返回 403
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(
                    call_tool(
                        saved["id"],
                        ToolCall(tool="read_page", arguments={}),
                        db=db,
                        current_user=admin_user,
                    )
                )
            self.assertEqual(ctx.exception.status_code, 403)

            # extract 在白名单内且 readOnlyHint=True，应允许调用成功
            res = asyncio.run(
                call_tool(
                    saved["id"],
                    ToolCall(tool="extract", arguments={"url": "https://ok.example"}),
                    db=db,
                    current_user=admin_user,
                )
            )
            self.assertIn("https://ok.example", json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()

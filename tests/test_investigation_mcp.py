import unittest

import httpx
from mcp.server.fastmcp.exceptions import ToolError

from scripts.investigation_mcp import build_server


class InvestigationMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_read_only_and_version_conflict(self):
        requests = []

        def handler(request):
            requests.append(request)
            if request.method == "PATCH":
                return httpx.Response(409, json={"detail": "private"})
            return httpx.Response(200, json=[])

        with httpx.Client(base_url="http://testserver", transport=httpx.MockTransport(handler)) as client:
            server = build_server(client)
            self.assertEqual({tool.name for tool in await server.list_tools()}, {
                "list_signals", "list_investigations", "get_investigation",
            })
            await server.call_tool("list_signals", {"store": "A", "day": "2026-12-07"})
            self.assertEqual(requests[0].url.path, "/api/investigations/signals")
            self.assertEqual(requests[0].url.params["store"], "A")
            writable = build_server(client, allow_writes=True)
            with self.assertRaisesRegex(ToolError, "409") as caught:
                await writable.call_tool("update_investigation", {
                    "case_id": 7, "version": 1, "status": "needs_data",
                })
            self.assertNotIn("private", str(caught.exception))
            self.assertEqual(requests[-1].url.path, "/api/investigations/7")
            self.assertEqual(len(requests), 2)

"""P2-S6 离线单元测试：MCP 诊断透传、缓存统计/清理与类目别名管理。"""
from __future__ import annotations

import asyncio
import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from app.auth.dependencies import get_current_admin
from app.auth.schemas import UserInfo
from app.db.models import Base, CategoryAlias, McpQueryCache
from app.db.session import build_session_factory, ensure_sqlite_dev_schema
from app.integrations.mcp_client import McpError
from app.routes.settings import (
    McpSettings,
    clear_mcp_cache,
    create_connection,
    delete_category_alias,
    get_mcp_cache,
    list_category_aliases,
    router,
    test_draft,
    test_saved,
)


def _make_user(role: str = "user") -> UserInfo:
    return UserInfo(
        username=f"test_{role}",
        display_name="测试用户" if role == "user" else "管理员",
        role=role,
        is_active=True,
    )


class _FailingSessionCtx:
    def __init__(self, exc: McpError) -> None:
        self._exc = exc

    async def __aenter__(self):
        raise self._exc

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _OkSessionCtx:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, tb):
        return False


class TestSettingsCacheAliasesAndDiagnostics(unittest.TestCase):
    def setUp(self) -> None:
        self.sessions = build_session_factory("sqlite:///:memory:")
        engine = self.sessions.kw["bind"]
        Base.metadata.create_all(engine)
        ensure_sqlite_dev_schema(engine)
        self.normal_user = _make_user("user")
        self.admin_user = _make_user("admin")

    def tearDown(self) -> None:
        self.sessions.kw["bind"].dispose()

    def test_router_static_routes_precede_dynamic_connection_id(self) -> None:
        paths = [route.path for route in router.routes]
        cache_idx = paths.index("/api/settings/mcp/cache")
        aliases_idx = paths.index("/api/settings/mcp/aliases")
        alias_del_idx = paths.index("/api/settings/mcp/aliases/{alias_id}")
        dyn_idx = paths.index("/api/settings/mcp/{connection_id}")
        self.assertLess(cache_idx, dyn_idx)
        self.assertLess(aliases_idx, dyn_idx)
        self.assertLess(alias_del_idx, dyn_idx)

    def test_mcp_test_passthrough_diagnostic_on_error_and_success(self) -> None:
        diag = {
            "error_code": "mcp_http_401",
            "stage": "initialize",
            "transport": "streamable_http",
            "retry_count": 0,
            "http_status": 401,
            "hint": "请核对 Bearer 密钥",
        }
        err = McpError(
            "MCP 鉴权失败（HTTP 401）",
            error_code="mcp_http_401",
            stage="initialize",
            diagnostic=diag,
        )

        with self.sessions() as db:
            saved = create_connection(
                McpSettings(
                    name="diag-http",
                    transport="streamable_http",
                    endpoint="https://mock.local/mcp",
                ),
                db=db,
                current_user=self.normal_user,
            )

            with patch("app.routes.settings.McpClient") as mock_client:
                mock_client.return_value.session.return_value = _FailingSessionCtx(err)
                draft_resp = asyncio.run(
                    test_draft(
                        McpSettings(
                            name="diag-draft",
                            transport="streamable_http",
                            endpoint="https://mock.local/mcp",
                        ),
                        db=db,
                        current_user=self.normal_user,
                    )
                )
                saved_resp = asyncio.run(
                    test_saved(saved["id"], db=db, current_user=self.normal_user)
                )

            for resp in (draft_resp, saved_resp):
                self.assertIsInstance(resp, JSONResponse)
                self.assertEqual(resp.status_code, 503)
                payload = json.loads(resp.body.decode("utf-8"))
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["detail"], "MCP 鉴权失败（HTTP 401）")
                self.assertEqual(payload["diagnostic"]["error_code"], "mcp_http_401")
                self.assertEqual(payload["diagnostic"]["stage"], "initialize")
                self.assertEqual(payload["diagnostic"]["http_status"], 401)
                self.assertEqual(payload["diagnostic"]["retry_count"], 0)
                self.assertEqual(payload["diagnostic"]["hint"], "请核对 Bearer 密钥")

            # 无 diagnostic 的 McpError 也应补全结构化 diagnostic 字典
            plain_err = McpError("连接异常")
            with patch("app.routes.settings.McpClient") as mock_client:
                mock_client.return_value.session.return_value = _FailingSessionCtx(plain_err)
                plain_resp = asyncio.run(
                    test_saved(saved["id"], db=db, current_user=self.normal_user)
                )
            plain_payload = json.loads(plain_resp.body.decode("utf-8"))
            self.assertEqual(plain_resp.status_code, 503)
            self.assertFalse(plain_payload["ok"])
            self.assertEqual(plain_payload["diagnostic"]["error_code"], "mcp_connection_error")
            self.assertEqual(plain_payload["diagnostic"]["hint"], "连接异常")

            # 成功测试返回 ok=True、tools 与结构化诊断
            fake_tool = SimpleNamespace(
                name="search_products",
                model_dump=lambda **_: {"name": "search_products", "description": "搜索商品"},
            )
            with (
                patch("app.routes.settings.McpClient") as mock_client,
                patch("app.routes.settings.listed_tools", return_value=[fake_tool]),
            ):
                mock_client.return_value.session.return_value = _OkSessionCtx()
                ok_payload = asyncio.run(
                    test_saved(saved["id"], db=db, current_user=self.normal_user)
                )
            self.assertTrue(ok_payload["ok"])
            self.assertEqual(len(ok_payload["tools"]), 1)
            self.assertEqual(ok_payload["diagnostic"]["stage"], "listed_tools")
            self.assertEqual(ok_payload["diagnostic"]["tool_count"], 1)
            self.assertIsInstance(ok_payload["elapsed_ms"], int)

    def test_mcp_cache_summary_and_admin_clear(self) -> None:
        with self.sessions() as db:
            db.add_all(
                [
                    McpQueryCache(
                        dataset="tmall",
                        operation="query_metrics",
                        normalized_params_hash="h1",
                        data_through="2026-09",
                        payload={"rows": []},
                        created_at=datetime(2026, 10, 1, 8, 0, 0),
                        updated_at=datetime(2026, 10, 1, 8, 0, 0),
                    ),
                    McpQueryCache(
                        dataset="tmall",
                        operation="search_values",
                        normalized_params_hash="h2",
                        data_through="2026-10",
                        payload={"values": []},
                        created_at=datetime(2026, 11, 2, 9, 30, 0),
                        updated_at=datetime(2026, 11, 2, 9, 30, 0),
                    ),
                    McpQueryCache(
                        dataset="jd",
                        operation="query_metrics",
                        normalized_params_hash="h3",
                        data_through="2026-10",
                        payload={"rows": []},
                        created_at=datetime(2026, 11, 1, 7, 0, 0),
                        updated_at=datetime(2026, 11, 1, 7, 0, 0),
                    ),
                ]
            )
            db.commit()

            summary = get_mcp_cache(db=db, current_user=self.normal_user)
            self.assertEqual(summary["total_entries"], 3)
            self.assertEqual(summary["by_dataset"], {"tmall": 2, "jd": 1})
            self.assertEqual(summary["by_operation"], {"query_metrics": 2, "search_values": 1})
            self.assertEqual(summary["latest_data_through"], "2026-10")
            self.assertEqual(summary["latest_updated_at"], "2026-11-02T09:30:00")
            self.assertEqual(len(summary["items"]), 3)
            # McpQueryCache 表无 hit_count 字段，绝不编造假统计字段
            self.assertNotIn("hit_count", summary)

            # 普通用户无权通过 get_current_admin 门禁
            with self.assertRaises(HTTPException) as ctx:
                get_current_admin(self.normal_user)
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertEqual(get_current_admin(self.admin_user).role, "admin")

            # 管理员按 dataset 清理生效
            cleared_tmall = clear_mcp_cache(
                dataset="tmall", db=db, current_user=self.admin_user
            )
            self.assertEqual(cleared_tmall, {"deleted": 2})

            after_partial = get_mcp_cache(db=db, current_user=self.normal_user)
            self.assertEqual(after_partial["total_entries"], 1)
            self.assertEqual(after_partial["by_dataset"], {"jd": 1})

            # 管理员全量清理生效
            cleared_all = clear_mcp_cache(dataset=None, db=db, current_user=self.admin_user)
            self.assertEqual(cleared_all, {"deleted": 1})

            empty_summary = get_mcp_cache(db=db, current_user=self.normal_user)
            self.assertEqual(empty_summary["total_entries"], 0)
            self.assertEqual(empty_summary["items"], [])

    def test_mcp_aliases_filter_like_escape_and_admin_delete(self) -> None:
        with self.sessions() as db:
            a1 = CategoryAlias(
                platform="tmall",
                user_term="100%纯棉",
                field="brand",
                canonical_value="纯棉T恤",
                confirmed=True,
                created_at=datetime(2026, 11, 1, 10, 0, 0),
            )
            a2 = CategoryAlias(
                platform="jd",
                user_term="air_fryer",
                field="category_l3",
                canonical_value="空气炸锅",
                confirmed=True,
                created_at=datetime(2026, 11, 2, 10, 0, 0),
            )
            a3 = CategoryAlias(
                platform="tmall",
                user_term="意式咖啡机",
                field="category",
                canonical_value="泵压式咖啡机",
                confirmed=False,
                created_at=datetime(2026, 11, 3, 10, 0, 0),
            )
            db.add_all([a1, a2, a3])
            db.commit()
            db.refresh(a1)
            db.refresh(a2)
            db.refresh(a3)

            all_items = list_category_aliases(db=db, current_user=self.normal_user)
            self.assertEqual(len(all_items), 3)
            self.assertEqual(
                set(all_items[0].keys()),
                {
                    "id",
                    "platform",
                    "user_term",
                    "field",
                    "canonical_value",
                    "confirmed",
                    "created_at",
                },
            )

            tmall_items = list_category_aliases(
                platform="tmall", db=db, current_user=self.normal_user
            )
            self.assertEqual([item["id"] for item in tmall_items], [a3.id, a1.id])

            # LIKE 通配符 % 和 _ 必须被转义，不能匹配全部记录
            pct_items = list_category_aliases(q="%", db=db, current_user=self.normal_user)
            self.assertEqual([item["user_term"] for item in pct_items], ["100%纯棉"])

            underscore_items = list_category_aliases(
                q="_", db=db, current_user=self.normal_user
            )
            self.assertEqual([item["user_term"] for item in underscore_items], ["air_fryer"])

            # 普通用户受 get_current_admin 保护（403）
            with self.assertRaises(HTTPException) as ctx:
                get_current_admin(self.normal_user)
            self.assertEqual(ctx.exception.status_code, 403)

            # 不存在的 alias_id 返回 404
            with self.assertRaises(HTTPException) as not_found_ctx:
                delete_category_alias(999999, db=db, current_user=self.admin_user)
            self.assertEqual(not_found_ctx.exception.status_code, 404)

            # 管理员删除成功
            deleted = delete_category_alias(a2.id, db=db, current_user=self.admin_user)
            self.assertEqual(deleted, {"deleted": True, "id": a2.id})

            remaining = list_category_aliases(db=db, current_user=self.normal_user)
            self.assertEqual(len(remaining), 2)
            self.assertNotIn(a2.id, [item["id"] for item in remaining])


if __name__ == "__main__":
    unittest.main()

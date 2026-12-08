from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.db.session import _dialect_column_def, ensure_database_schema
from app.env import Settings
from app.integrations.mcp_client import tool_error_message
from app.main import create_app


class ResearchRoutesPgAndMcpErrorTests(unittest.TestCase):
    def test_spa_research_route_returns_200(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_url = f"sqlite:///{Path(td) / 'spa.db'}"
            settings = Settings(database_url=db_url, scheduler_enabled=False, deepseek_key="")
            app = create_app(settings=settings)
            with TestClient(app) as client:
                resp = client.get("/research")
                self.assertEqual(resp.status_code, 200)
                self.assertIn('<div id="root">', resp.text)

    def test_postgres_migration_adds_dev_report_columns_with_pg_ddl(self) -> None:
        self.assertEqual(_dialect_column_def("postgresql", "DATETIME"), "TIMESTAMP")
        self.assertEqual(
            _dialect_column_def("postgresql", "JSON NOT NULL DEFAULT '[]'"),
            "JSON NOT NULL DEFAULT '[]'::json",
        )
        self.assertEqual(
            _dialect_column_def("postgresql", "BOOLEAN NOT NULL DEFAULT 0"),
            "BOOLEAN NOT NULL DEFAULT FALSE",
        )

        executed_sqls: list[str] = []
        fake_pg_conn = MagicMock()
        fake_pg_conn.dialect.name = "postgresql"
        fake_pg_conn.execute.side_effect = lambda stmt, *a, **kw: executed_sqls.append(str(stmt))
        fake_inspector = MagicMock()
        fake_inspector.has_table.side_effect = lambda t: t == "research"
        fake_inspector.get_columns.return_value = [
            {"name": "id"},
            {"name": "topic"},
            {"name": "kind"},
        ]

        with (
            patch("app.db.session.inspect", return_value=fake_inspector),
            patch("app.db.models.CategoryAlias.__table__.create"),
            patch("app.db.models.McpQueryCache.__table__.create"),
        ):
            ensure_database_schema(fake_pg_conn)

        research_alters = [s for s in executed_sqls if "ALTER TABLE research" in s]
        self.assertTrue(
            any("ADD COLUMN IF NOT EXISTS dev_report_text TEXT" in s for s in research_alters)
        )
        self.assertTrue(
            any(
                "ADD COLUMN IF NOT EXISTS dev_report_distribution JSON NOT NULL DEFAULT '[]'::json"
                in s
                for s in research_alters
            )
        )
        self.assertTrue(
            any(
                "ADD COLUMN IF NOT EXISTS dev_report_updated_at TIMESTAMP" in s
                for s in research_alters
            )
        )
        self.assertTrue(all("DATETIME" not in s and "DEFAULT 0" not in s for s in executed_sqls))

    def test_sqlite_migration_adds_dev_report_columns(self) -> None:
        eng = create_engine("sqlite:///:memory:")
        with eng.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE research (id INTEGER PRIMARY KEY, kind VARCHAR(20), topic VARCHAR(180))"
                )
            )
            ensure_database_schema(conn)
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(research)")).all()}
            self.assertTrue(
                {"dev_report_text", "dev_report_distribution", "dev_report_updated_at"} <= cols
            )

    def test_query_mcp_source_passes_through_iserror_content(self) -> None:
        err_text = "Error: Input validation failed: Field input.keywords must be array"
        fake_err_res = SimpleNamespace(
            isError=True,
            content=[SimpleNamespace(type="text", text=err_text)],
            structuredContent=None,
        )
        self.assertIn(err_text, tool_error_message(fake_err_res))

        with tempfile.TemporaryDirectory() as td:
            db_url = f"sqlite:///{Path(td) / 'mcp_err.db'}"
            settings = Settings(database_url=db_url, scheduler_enabled=False, deepseek_key="")
            app = create_app(settings=settings)
            with TestClient(app) as client:
                tok = client.post(
                    "/api/auth/login",
                    json={
                        "username": settings.admin_username,
                        "password": settings.admin_password,
                    },
                ).json()["access_token"]
                hdrs = {"Authorization": f"Bearer {tok}"}
                rid = client.post("/api/research", json={"topic": "火锅"}, headers=hdrs).json()[
                    "id"
                ]
                cid = client.post(
                    "/api/settings/mcp",
                    json={
                        "name": "apify-test",
                        "transport": "streamable_http",
                        "endpoint": "https://mcp.apify.com/sse",
                        "enabled": True,
                    },
                    headers=hdrs,
                ).json()["id"]

                class FakeSession:
                    async def __aenter__(self):
                        return self

                    async def __aexit__(self, *args):
                        return False

                    async def call_tool(self, tool, args):
                        return fake_err_res

                with patch("app.routes.selection.McpClient.session", return_value=FakeSession()):
                    resp = client.post(
                        f"/api/research/{rid}/sources/mcp",
                        json={
                            "connection_id": cid,
                            "tool": "zen-studio--rednote-search-scraper",
                            "arguments": {"keywords": "火锅"},
                        },
                        headers=hdrs,
                    )
                self.assertEqual(resp.status_code, 502)
                self.assertIn(err_text, resp.json().get("detail", ""))

    def test_copy_generation_saves_and_manages_history(self) -> None:
        fake_listing_result = {
            "agent_name": "ProductListingAgent",
            "listing": {
                "title": "无雾静音加湿器 4L大容量卧室婴儿孕妇可用上加水",
                "bullets": [
                    "冷蒸发无雾不打湿桌面",
                    "睡眠档24dB低噪运行",
                    "4L上加水可拆洗水箱",
                    "智能恒湿缺水断电保护",
                ],
                "description": "适用20-35平米卧室与空调房，冷蒸发无白粉。",
                "search_terms": "无雾加湿器 卧室静音 婴儿加湿器 上加水",
                "quality_score": {
                    "overall_score": 91,
                    "grade": "A",
                    "dimensions": [{"key": "compliance", "label": "广告法合规", "score": 98}],
                    "suggestions": ["可补充滤芯更换周期说明"],
                },
                "keyword_coverage": {"coverage_rate": 100.0},
            },
        }
        with tempfile.TemporaryDirectory() as td:
            db_url = f"sqlite:///{Path(td) / 'copy.db'}"
            settings = Settings(database_url=db_url, scheduler_enabled=False, deepseek_key="")
            app = create_app(settings=settings)
            with TestClient(app) as client:
                tok = client.post(
                    "/api/auth/login",
                    json={
                        "username": settings.admin_username,
                        "password": settings.admin_password,
                    },
                ).json()["access_token"]
                hdrs = {"Authorization": f"Bearer {tok}"}
                with patch.object(app.state.listing_agent, "run", return_value=fake_listing_result):
                    created = client.post(
                        "/api/copy",
                        json={
                            "platform": "天猫",
                            "keywords": "无雾加湿器 卧室静音",
                            "product": "冷蒸发无雾加湿器 4L 24dB",
                        },
                        headers=hdrs,
                    )
                self.assertEqual(created.status_code, 200)
                body = created.json()
                self.assertGreater(body["id"], 0)
                self.assertEqual(body["quality_score"]["overall_score"], 91)

                hist = client.get("/api/copy/history", headers=hdrs)
                self.assertEqual(hist.status_code, 200)
                items = hist.json()
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["title"], fake_listing_result["listing"]["title"])

                deleted = client.delete(f"/api/copy/history/{body['id']}", headers=hdrs)
                self.assertEqual(deleted.status_code, 204)
                self.assertEqual(client.get("/api/copy/history", headers=hdrs).json(), [])


if __name__ == "__main__":
    unittest.main()

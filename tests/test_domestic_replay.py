from unittest import TestCase
from unittest.mock import patch

from app.db.models import McpQueryCache
from app.db.session import build_session_factory
from scripts.replay_domestic_mcp import replay


class DomesticReplayTest(TestCase):
    def test_local_only_including_miss_and_invalid_payload(self):
        sessions = build_session_factory("sqlite:///:memory:")
        engine = sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        McpQueryCache.__table__.create(engine)
        with sessions.begin() as db:
            for i, (platform, rows) in enumerate([
                ("jd", [{"skuId": 1, "price": {"amount": 98}}]),
                ("tmall", [{"error": "upstream"}]),
                ("douyin", [{"title": "外套"}]),
                ("amazon", [{"title": "other"}]),
            ]):
                db.add(McpQueryCache(dataset=platform, operation="query_metrics",
                                     normalized_params_hash=str(i), data_through="2026-09",
                                     payload={"results": rows}))
        with patch("app.integrations.mcp_client.McpClient.session") as external:
            self.assertEqual(replay(sessions), {
                ("jd", "query_metrics", "ok"): 1,
                ("tmall", "query_metrics", "invalid"): 1,
                ("douyin", "query_metrics", "ok"): 1,
            })
            with patch("scripts.replay_domestic_mcp._lookup_mcp_query_cache", return_value=None):
                self.assertEqual(sum(n for key, n in replay(sessions).items() if key[-1] == "invalid"), 3)
            external.assert_not_called()

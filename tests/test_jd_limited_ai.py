import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.jd_limited_ai import LimitedRouter, NETWORK, PROMPT, request


class LimitedTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name) / "sample"
        self.home.mkdir()
        self.router = LimitedRouter(self.home, 2, "test")
        self.calls = []
        mocked = patch("scripts.jd_limited_ai.request", side_effect=self.request)
        self.stub = mocked.start()
        self.addCleanup(mocked.stop)

    def request(self, method, path, key, **kwargs):
        self.calls.append(method)
        if method == "GET":
            return {"is_available": True, "balance_infos": [{"currency": "CNY", "total_balance": "2"}]}
        self.assertEqual(path, "/chat/completions")
        self.assertEqual(kwargs["json"]["max_tokens"], 128)
        self.assertNotIn("tools", kwargs["json"])
        return {"id": "receipt", "usage": {"prompt_tokens": 150, "completion_tokens": 10,
                "prompt_cache_hit_tokens": 0, "total_tokens": 160},
                "choices": [{"message": {"content": '{"topic":"market"}'}}]}

    def ask(self, question):
        return self.router.complete([{"role": "system", "content": PROMPT},
            {"role": "user", "content": json.dumps({"prior": None, "question": question})}],
            structured=True, concise=True)

    def test_no_replay_on_restart_or_limit_change(self):
        self.ask("邻店呢？")
        self.router = LimitedRouter(self.home, 2, "test")
        with self.assertRaises(ValueError):
            self.ask("邻店呢")
        with self.assertRaises(ValueError):
            LimitedRouter(self.home, 3, "test")
        self.ask("有没有缺口")
        with self.assertRaises(ValueError):
            self.ask("还能再问吗")
        self.assertEqual(self.calls, ["GET", "POST"] * 2)
        with sqlite3.connect(self.router.path) as db:
            self.assertEqual(db.execute("SELECT SUM(prompt+completion) FROM attempts").fetchone(), (320,))
        db.close()

    def test_no_send(self):
        for question in ("电话是多少", "https://example.com", "来逛的人没怎么少，为什么掏钱的人却少了一大截？"):
            with self.assertRaises(ValueError):
                self.ask(question)
        (self.home / "STOP").touch()
        with self.assertRaises(ValueError):
            self.ask("同行怎么样")
        self.stub.assert_not_called()

    def test_timeout_blocks_all_samples(self):
        self.stub.side_effect = [self.request("GET", "", ""), TimeoutError()]
        with self.assertRaises(TimeoutError):
            self.ask("怎么回事")
        self.router = LimitedRouter(self.home.parent / "other", 1, "test")
        with self.assertRaises(ValueError):
            self.ask("为何如此")
        self.assertEqual(self.stub.call_count, 2)

    def test_fixed_http_target_and_network_scope(self):
        def check(method, url, **kwargs):
            self.assertTrue(NETWORK.get())
            self.assertEqual((method, url), ("POST", "https://api.deepseek.com/chat/completions"))
            self.assertFalse(kwargs["follow_redirects"])
            self.assertFalse(kwargs["trust_env"])
            data = kwargs["json"]
            self.assertEqual(data["model"], "deepseek-flash")
            self.assertEqual(len(data["messages"]), 2)
            self.assertEqual(json.loads(data["messages"][1]["content"]),
                             {"question": "为何这么安静", "prior": None})
            raise TimeoutError()

        self.stub.side_effect = lambda method, path, key, **kw: (
            self.request(method, path, key) if method == "GET" else request(method, path, key, **kw))
        with patch("scripts.jd_limited_ai.httpx.request", side_effect=check), self.assertRaises(TimeoutError):
            self.ask("为何这么安静")
        self.assertFalse(NETWORK.get())
        self.assertNotIn("为何这么安静".encode(), self.router.path.read_bytes())

    def test_missing_usage_is_not_success(self):
        self.stub.side_effect = [self.request("GET", "", ""), {"id": "no-usage"}]
        with self.assertRaises(KeyError):
            self.ask("这回如何")
        with self.assertRaises(ValueError):
            self.ask("那下回呢")
        self.assertEqual(self.stub.call_count, 2)

    def test_low_balance(self):
        self.stub.side_effect = [{"is_available": False}]
        with self.assertRaises(ValueError):
            self.ask("生意如何")
        self.assertEqual(self.stub.call_count, 1)

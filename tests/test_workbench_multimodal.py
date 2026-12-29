"""工作台图片分析与语音转文字独立回归测试。"""
from __future__ import annotations

import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("RAG_EMBEDDING_PROVIDER", "disabled")

from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user
from app.auth.schemas import UserInfo
from app.db.models import Base
from app.db.session import build_session_factory, ensure_database_schema
from app.deps import get_db
from app.main import app
from app.services import workbench as svc
from app.services import workbench_multimodal as mm

_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+"
    "X2e0AAAAASUVORK5CYII="
)
_TINY_PNG_URI = f"data:image/png;base64,{_TINY_PNG_B64}"


class _FakeHttpResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self.is_success = 200 <= status_code < 300
        self._payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx

            req = httpx.Request("POST", "https://example.com/v1/chat/completions")
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError("err", request=req, response=resp)

    def json(self):
        return self._payload


class _FakeLLM:
    api_key = "test-key"

    def __init__(self, reply_payload: dict):
        self.reply_payload = reply_payload
        self.seen_messages: list[str] = []

    def generate(self, system: str, user: str, **_kwargs):
        self.seen_messages.append(user)
        return json.dumps(self.reply_payload, ensure_ascii=False)

    def complete(self, messages, structured=True, **_kwargs):
        self.seen_messages.append(str(messages))
        return json.dumps(self.reply_payload, ensure_ascii=False)


class WorkbenchMultimodalUnitTests(unittest.TestCase):
    def test_validate_chat_images_accepts_valid_and_rejects_bad(self):
        cleaned = mm.validate_chat_images([_TINY_PNG_URI])
        self.assertEqual(len(cleaned), 1)
        self.assertTrue(cleaned[0].startswith("data:image/png;base64,"))

        with self.assertRaises(ValueError):
            mm.validate_chat_images([_TINY_PNG_URI] * 4)
        with self.assertRaises(ValueError):
            mm.validate_chat_images(["https://evil.example/a.png"])
        with self.assertRaises(ValueError):
            mm.validate_chat_images(["data:image/png;base64,not!!valid"])
        oversized = base64.b64encode(b"\x00" * (mm.MAX_IMAGE_BYTES + 1)).decode("ascii")
        with self.assertRaises(ValueError):
            mm.validate_chat_images([f"data:image/png;base64,{oversized}"])

    def test_analyze_chat_images_calls_vision_endpoint_and_handles_errors(self):
        with self.assertRaises(ValueError):
            mm.analyze_chat_images({"base_url": "", "model": "v", "api_key": ""}, [_TINY_PNG_URI])

        captured = {}

        def fake_post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["json"] = json
            return _FakeHttpResponse(200, {
                "choices": [{"message": {"content": "商品标题：冰丝防晒开衫，平台：天猫，售价 159 元"}}],
            })

        with patch("httpx.Client.post", new=fake_post):
            summary = mm.analyze_chat_images(
                {"base_url": "https://api.example.com/v1", "model": "deepseek-flash", "api_key": "sk-test"},
                [_TINY_PNG_URI],
                "按这张图建个竞品方案",
            )
        self.assertIn("冰丝防晒开衫", summary)
        self.assertEqual(captured["url"], "https://api.example.com/v1/chat/completions")
        self.assertEqual(captured["json"]["model"], "deepseek-flash")

        def fake_401(self, url, headers=None, json=None):
            return _FakeHttpResponse(401, {})

        with patch("httpx.Client.post", new=fake_401):
            with self.assertRaises(RuntimeError) as ctx:
                mm.analyze_chat_images(
                    {"base_url": "https://api.example.com/v1", "model": "v", "api_key": "bad"},
                    [_TINY_PNG_URI],
                )
        self.assertIn("鉴权失败", str(ctx.exception))

    def test_transcribe_audio_normalizes_mime_and_calls_asr(self):
        with self.assertRaises(ValueError):
            mm.transcribe_audio({"base_url": "https://x", "model": "qwen3-asr-flash", "api_key": "k"}, b"")
        with self.assertRaises(ValueError):
            mm.transcribe_audio({"base_url": "https://x", "model": "qwen3-asr-flash", "api_key": ""}, b"1234")

        captured = {}

        def fake_post(self, url, headers=None, json=None):
            captured["json"] = json
            return _FakeHttpResponse(200, {
                "choices": [{"message": {"content": "帮我看一下天猫店销量最高的那款连衣裙"}}],
            })

        with patch("httpx.Client.post", new=fake_post):
            res = mm.transcribe_audio(
                {"base_url": "https://api.example.com/v1", "model": "qwen3-asr-flash", "api_key": "sk-test"},
                b"RIFFfakewavbytes",
                content_type="audio/webm;codecs=opus",
                filename="voice.webm",
            )
        self.assertEqual(res["text"], "帮我看一下天猫店销量最高的那款连衣裙")
        data_uri = captured["json"]["messages"][0]["content"][0]["input_audio"]["data"]
        self.assertTrue(data_uri.startswith("data:audio/webm;base64,"))
        self.assertEqual(captured["json"]["asr_options"]["language"], "zh")

    def test_compose_playbook_with_image_preserves_extracted_keyword(self):
        fake_llm = _FakeLLM({
            "mode": "plan",
            "assistant_reply": "已根据截图里的冰丝防晒开衫搭好跨市场热度与热销列表方案。",
            "playbook": {
                "id": "p_img",
                "name": "冰丝防晒开衫竞品分析",
                "target": {"keyword": "冰丝防晒开衫", "platform": "tmall", "metric": "月销量"},
                "blocks": [
                    {"id": "b1", "stage": 1, "type": "market_trend", "title": "跨市场热度与搜索量",
                     "params": {"keyword": "冰丝防晒开衫", "metric": "月销量"}, "needs_approval": False},
                ],
                "schedule": {"enabled": False, "interval_minutes": 1440},
            },
        })
        empty_pb = {"id": "p0", "name": "新方案", "is_new": True, "blocks": [], "target": {}, "chat_history": []}
        with patch("app.services.workbench_multimodal.analyze_chat_images", return_value="可提取信息：冰丝防晒开衫，平台天猫，价格 159 元"):
            res = svc.compose_playbook(
                fake_llm,
                "帮我按这张截图建一个市场热度分析方案",
                empty_pb,
                ["素雅女装天猫旗舰店"],
                chat_mode="auto",
                images=[_TINY_PNG_URI],
            )
        self.assertEqual(res["mode"], "plan")
        self.assertEqual(res["playbook"]["target"]["keyword"], "冰丝防晒开衫")
        self.assertIn("冰丝防晒开衫", res.get("image_analysis", ""))

    def test_compose_playbook_returns_friendly_message_when_vision_fails(self):
        fake_llm = _FakeLLM({"mode": "chat", "assistant_reply": "should not reach"})
        empty_pb = {"id": "p0", "name": "新方案", "is_new": True, "blocks": [], "target": {}, "chat_history": []}
        with patch("app.services.workbench_multimodal.analyze_chat_images", side_effect=ValueError("尚未配置视觉模型密钥")):
            res = svc.compose_playbook(
                fake_llm,
                "",
                empty_pb,
                [],
                chat_mode="auto",
                images=[_TINY_PNG_URI],
            )
        self.assertEqual(res["mode"], "chat")
        self.assertIn("尚未配置视觉模型密钥", res["assistant_reply"])
        self.assertEqual(fake_llm.seen_messages, [])


class WorkbenchMultimodalRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(cls._tmpdir.name) / "multimodal_test.db"
        cls.session_factory = build_session_factory(f"sqlite:///{db_path.as_posix()}")
        cls.engine = cls.session_factory.kw["bind"]
        Base.metadata.create_all(bind=cls.engine)
        svc.workbench_model_settings.metadata.create_all(bind=cls.engine)
        ensure_database_schema(cls.engine)
        cls.db = cls.session_factory()
        app.dependency_overrides[get_current_user] = lambda: UserInfo(
            id=1, username="tester", display_name="测试员", role="admin", is_active=True,
        )
        app.dependency_overrides[get_db] = lambda: cls.db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.clear()
        cls.db.close()
        cls.engine.dispose()
        cls._tmpdir.cleanup()

    def test_model_settings_includes_asr_llm_and_tests_with_audio(self):
        resp = self.client.get("/api/workbench/settings/models")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("asr_llm", data)
        self.assertIn("vision_llm", data)
        self.assertIn("text_llm", data)

        captured = {}

        def fake_post(url, timeout=10, follow_redirects=False, headers=None, json=None):
            captured["json"] = json
            return _FakeHttpResponse(200, {"choices": [{"message": {"content": "嗯。"}}]})

        with patch("httpx.post", side_effect=fake_post):
            test_resp = self.client.post(
                "/api/workbench/settings/models/test",
                json={"role": "asr_llm", "base_url": "https://api.example.com/v1", "model": "qwen3-asr-flash", "api_key": "sk-test"},
            )
        self.assertEqual(test_resp.status_code, 200)
        self.assertTrue(test_resp.json()["ok"])
        self.assertEqual(captured["json"]["messages"][0]["content"][0]["type"], "input_audio")

    def test_compose_route_rejects_empty_and_accepts_image_only(self):
        bad = self.client.post("/api/workbench/compose", json={"message": "   ", "images": [], "playbook": {}})
        self.assertEqual(bad.status_code, 422)

        with patch.object(svc, "compose_playbook", return_value={"mode": "chat", "reply": "看清了", "assistant_reply": "看清了", "playbook": {}, "needs_approval": False}) as mock_compose:
            ok = self.client.post(
                "/api/workbench/compose",
                json={"message": "", "images": [_TINY_PNG_URI], "playbook": {}},
            )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(mock_compose.call_args.kwargs["images"], [_TINY_PNG_URI])

    def test_transcribe_route_handles_upload_and_empty_audio(self):
        with patch.object(mm, "transcribe_audio", return_value={"text": "查一下连衣裙销量", "model": "qwen3-asr-flash"}):
            ok = self.client.post(
                "/api/workbench/transcribe",
                files={"file": ("voice.webm", b"fake-audio-payload", "audio/webm")},
            )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["text"], "查一下连衣裙销量")

        empty = self.client.post(
            "/api/workbench/transcribe",
            files={"file": ("voice.webm", b"", "audio/webm")},
        )
        self.assertEqual(empty.status_code, 422)


if __name__ == "__main__":
    unittest.main()

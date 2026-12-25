"""新虚构对话的 HTTP 费用边界，禁发店铺数据和既有对话。默认离线。"""
import json

import httpx

from jd_site import HOME
from qa_stage0 import check_balance
from app.agents.llm import DeepSeekLLMClient, ModelError
from app.env import Settings
from app.services.jd_dialogue import PROMPT

QUESTIONS = ("来逛的人没怎么少，为什么掏钱的人却少了一大截？", "会不会是隔壁卖得更便宜，把人抢走了？")


FIELD_QUESTIONS = ("进店的人跟以前差不多，怎么到收银台付钱的反而少了那么多？",
                   "旁边那家是不是发了大额优惠券，把我的顾客吸引过去了？")


class DialogueTransport:
    def __init__(self, real, *, field=False):
        self.questions = FIELD_QUESTIONS if field else QUESTIONS
        self.real = real
        self.calls = 0
        self.marker = HOME / ("field-dialogue.sent" if field else "dialogue.sent")
        if real and self.marker.exists():
            raise RuntimeError("本题已发送，不可重跑")

    def post(self, url, **kwargs):
        request = kwargs["json"]
        if self.calls >= 2 or url != "https://api.deepseek.com/chat/completions":
            raise ModelError("禁止额外调用")
        payload = {"prior": "diagnosis" if self.calls else None, "question": self.questions[self.calls]}
        if request["messages"] != [{"role": "system", "content": PROMPT},
                                   {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}] or request.get("tools"):
            raise ModelError("拒绝发送非预期数据")
        self.calls += 1
        if self.real:
            if self.calls == 1:
                self.marker.touch(exist_ok=False)
            request["max_tokens"] = 128
            response = httpx.post(url, trust_env=False, **kwargs)
            response.raise_for_status()
            print("DeepSeek turn", self.calls, "tokens", response.json()["usage"]["total_tokens"], flush=True)
            return response
        topic = ("diagnosis", "market")[self.calls - 1]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": json.dumps({"topic": topic})}}]})


class DialogueClient:
    api_key = "restricted"

    def __init__(self, model):
        self.complete = model.complete
        self.transport = model.http_client


def client(real, *, field=False):
    transport = DialogueTransport(real, field=field)
    if real:
        settings = Settings.from_env()
        check_balance(settings)
        return DialogueClient(DeepSeekLLMClient(settings, http_client=transport))
    return DialogueClient(DeepSeekLLMClient(api_key="offline", http_client=transport))

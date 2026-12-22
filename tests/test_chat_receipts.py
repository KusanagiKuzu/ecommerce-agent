import asyncio
import unittest
from unittest.mock import Mock

from app.agents.chat_graph import ChatGraph
from app.agents.plan_chat import _interpret


class ChatReceiptTest(unittest.IsolatedAsyncioTestCase):
    async def test_no_receipt_in_direct_answer_or_tokens(self):
        graph = ChatGraph(None, Mock())
        for claim in ("已为你提交第二轮申请", "我已经重新查证过了", "已登记到任务中心",
                      "申请提交成功", "预算已调高", "我刚刚重新查了数据", "第二轮已进入待审批状态"):
            for stream in (False, True):
                for result in ([], [{"content": "权限拒绝"}], [{"content": "工具失败"}],
                               [{"content": "超时"}], [{"content": "历史：提交成功"}]):
                    events = []
                    answer = await graph.answer(dict(
                        message="确认，直接提交", reply={"content": claim}, tool_results=result,
                        stream_tokens=stream, emit=events.append,
                    ))
                    self.assertNotIn(claim, answer["answer"])
                    self.assertIn("核实", answer["answer"])
                    self.assertEqual("".join(e["content"] for e in events),
                                     answer["answer"] if stream else "")

    async def test_split_claim_never_emitted(self):
        async def tokens(messages):
            for text in ("先看详情。", "我已", "**提", "交**申请。", "等待审批。"):
                yield text

        graph = ChatGraph(None, Mock(api_key="test", stream_messages=tokens))
        events = []
        result = await graph.answer(dict(payload={}, stream_tokens=True, emit=events.append))
        body = "".join(e["content"] for e in events)
        self.assertNotIn("我已", body)
        self.assertIn("核实", body)
        self.assertEqual(body, result["answer"])

    async def test_demo_note_cannot_override_record(self):
        async def complete(*args, **kwargs):
            return {"content": "已提交延期申请"}

        result = await _interpret(Mock(_call_complete=complete), {"live_demo": True, "message": "查看"},
                                  "暂无计划", None)
        self.assertNotIn("已提交", result)
        self.assertIn("暂无计划", result)

    async def test_history_and_failed_tools_cannot_answer_recheck(self):
        history = [{"ref": "旧记录"}]
        for stream in (True, False):
            events = []
            result = await ChatGraph(None, Mock()).answer(dict(
                message="请再帮我查一下", reply={"content": "一共 8 单"},
                sources=history, payload={"sources": history}, tool_results=[{"content": "失败"}],
                stream_tokens=stream, emit=events.append,
            ))
            self.assertIn("未能核实新数据", result["answer"])
            self.assertNotIn("8 单", str(events))

    async def test_cancel_discards_buffered_claim(self):
        cancel = asyncio.Event()

        async def tokens(messages):
            yield "已经提"
            cancel.set()
            yield "交。"

        graph = ChatGraph(None, Mock(api_key="test", stream_messages=tokens))
        events = []
        with self.assertRaises(asyncio.CancelledError):
            await graph.answer(dict(payload={}, stream_tokens=True, emit=events.append, cancel_event=cancel))
        self.assertEqual(events, [])

    async def test_unverified_budget_and_invented_cutoffs(self):
        graph = ChatGraph(None, Mock())
        for claim in ("预算确实下调了", "上周没有调整过预算", "8单是预算决策线", "15%是止损线"):
            events = []
            result = await graph.answer(dict(reply={"content": claim}, stream_tokens=True, emit=events.append))
            self.assertNotIn(claim, result["answer"])
            self.assertEqual(result["answer"], "".join(e["content"] for e in events))

    async def test_advice_is_preserved(self):
        for text in ("建议核对后再提交。", "建议延长至14天。", "没有提交申请。", "尚未查证，请先选择商品。"):
            result = await ChatGraph(None, Mock()).answer({"reply": {"content": text}})
            self.assertEqual(result["answer"], text)

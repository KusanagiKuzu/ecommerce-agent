"""Executable examples from the operator's acceptance guide. No model or MCP traffic."""
import re
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.agents.chat_graph import ChatGraph
from app.skills.registry import builtins
from app.skills.runtime import match


GUIDE = (Path(__file__).resolve().parents[1] / "docs/skill_scenarios.md").read_text(encoding="utf-8")


class SkillScenarioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.catalog = [
            dict(id=key, enabled=True, origin="builtin", **skill.model_dump(exclude={"instructions"}))
            for key, skill in builtins().items()
        ]

    async def test_operator_examples_and_tool_boundaries(self):
        graph = ChatGraph(object(), Mock(spec=["generate", "complete"]))
        seen = set()
        sections = re.split(r"(?m)^### (?=\d{2} )", GUIDE)[1:]
        self.assertEqual(len(sections), 12)
        with patch("app.agents.chat_graph.load_chat_tools") as discover:
            for section in sections:
                number, title = section.splitlines()[0].split(" ", 1)
                metadata = section.splitlines()[2]
                key = "builtin:" + re.search(r"技能标识 `([a-z0-9-]+)`", metadata)[1]
                seen.add(key)
                expected = set(re.findall(r"`(query_\w+)`", metadata))
                skill = builtins()[key]
                self.assertEqual(skill.display_name, title)
                self.assertEqual(set(skill.tools), expected)
                rows = re.findall(r"(?m)^\| (\d{2}[AB]) \| ([^|\n]+) \|", section)
                self.assertEqual([code for code, _ in rows], [number + "A", number + "B"])
                for code, question in rows:
                    with self.subTest(case=code, prompt=question):
                        selected = match(question, self.catalog)
                        self.assertIsNotNone(selected)
                        self.assertEqual(selected["id"], key)
                        state = await graph.prepare({
                            "message": question, "skill": skill.model_dump(), "use_local_tools": True,
                        })
                        if code in {"10A", "11A", "12A"}:
                            for attribute in ("独立电脑隔层", "水杯侧袋"):
                                self.assertIn(attribute, state["payload"]["question"])
                        self.assertEqual(state["payload"]["skill"], {
                            "role": skill.role, "instructions": skill.instructions,
                        })
                        self.assertEqual(set(state["tool_bindings"]), expected)
                        self.assertEqual({f["function"]["name"] for f in state.get("functions", [])}, expected)
                        self.assertTrue(all(t.connection_id == 0 for t in state["tool_bindings"].values()))
            discover.assert_not_called()
        self.assertEqual(seen, set(builtins()))

    def test_explicit_opt_out_ambiguity_and_billing(self):
        self.assertIsNone(match("卖点", self.catalog))
        self.assertEqual(match("请对比竞品定位、卖点、规格与价格策略", self.catalog)["id"],
                         "builtin:competitor-review")
        cases = re.findall(r"(?m)^\| (C0[1-4]) \| .*?测试匹配「([^」]+)」", GUIDE)
        self.assertEqual([code for code, _ in cases], ["C01", "C02", "C03", "C04"])
        for code, question in cases:
            with self.subTest(case=code):
                self.assertIsNone(match(question, self.catalog))

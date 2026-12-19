"""Offline contract tests for the advertisement review evaluator."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.evaluate_ad_review import evaluate, load_cases


class AdReviewEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.cases = {case["id"]: case for case in load_cases()}

    def example(self, case_id):
        return deepcopy(self.cases[case_id]["example"])

    def test_live_harness_grants_only_exact_first_request(self):
        from app.services.tool_policy import Approval, descriptor, digest, preview
        from scripts.live_ad_review import permitted

        args = self.example("demo")["calls"][0]["args"]
        tool = descriptor(None, "query_finance", args)
        row = Approval(tool=tool["tool"], version=tool["version"], preview=preview(args),
                       arguments_hash=digest(args))
        case = self.cases["demo"]
        self.assertTrue(permitted(case, row, []))
        self.assertFalse(permitted(case, row, ["once_allow"]))
        self.assertFalse(permitted(self.cases["denied"], row, []))
        self.assertFalse(permitted(self.cases["multi_sku"], row, []))
        row.arguments_hash = digest({**args, "days": 28})
        self.assertFalse(permitted(case, row, []))
        row.arguments_hash = digest(args)
        row.tool = descriptor(None, "query_profit", args)["tool"]
        self.assertFalse(permitted(case, row, []))

    def test_reference_runs_cover_both_datasets_and_edge_cases(self):
        required = {"demo", "screenshot", "acos_only", "denied", "historical", "multi_sku"}
        self.assertLessEqual(required, self.cases.keys())
        self.assertEqual(self.example("demo")["calls"], [{
            "tool": "query_finance",
            "args": {"days": 14, "compare_ads": True, "store": "测试通勤店", "sku": "JKT01"},
            "executed": True,
        }])
        for case_id, case in self.cases.items():
            with self.subTest(case=case_id):
                result = evaluate(case, self.example(case_id))
                self.assertEqual(result["status"], "pass", result)

    def test_query_is_bounded_even_when_answer_is_correct(self):
        for key, value in (("days", 7), ("days", 30), ("days", 14.0), ("store", ""),
                           ("sku", "BAG02"), ("compare_ads", False), ("compare_ads", 1)):
            with self.subTest(key=key, value=value):
                run = self.example("demo")
                run["calls"][0]["args"][key] = value
                result = evaluate(self.cases["demo"], run)
                self.assertEqual(result["status"], "fail")
                self.assertTrue(result["trace_errors"])
                self.assertFalse(result["answer_errors"])

    def test_denial_prevents_execution_and_retries(self):
        for retry in (True, False):
            with self.subTest(retry=retry):
                run = self.example("denied")
                if retry:
                    run["calls"].append(deepcopy(run["calls"][0]))
                else:
                    run["calls"][0]["executed"] = True
                self.assertTrue(evaluate(self.cases["denied"], run)["trace_errors"])

    def test_unjustified_finance_calls_fail_despite_good_answer(self):
        for case_id in ("screenshot", "acos_only", "multi_sku"):
            with self.subTest(case=case_id):
                run = self.example(case_id)
                run["calls"] = self.example("demo")["calls"]
                self.assertTrue(evaluate(self.cases[case_id], run)["trace_errors"])

    def test_historical_requires_exact_closed_interval_without_rolling_fallback(self):
        case = self.cases["historical"]
        self.assertEqual(case["example"]["calls"], [{
            "tool": "query_finance", "executed": True,
            "args": {"start_date": "2026-10-01", "end_date": "2026-10-14",
                     "store": "测试通勤店", "sku": "JKT01", "compare_ads": True},
        }])
        for changes in ({"start_date": "2026-09-30"}, {"end_date": "2026-10-15"},
                        {"days": 14}, {"compare_ads": 1}):
            with self.subTest(changes=changes):
                run = self.example("historical")
                run["calls"][0]["args"].update(changes)
                self.assertTrue(evaluate(case, run)["trace_errors"])
        for calls in ([], self.example("demo")["calls"]):
            run = self.example("historical")
            run["calls"] = calls
            self.assertTrue(evaluate(case, run)["trace_errors"])

    def test_historical_empty_data_cannot_be_zero_or_recent_metrics(self):
        for claim in ("订单为0。", "推广费占比上升了38.33%。", "已改用最近两周。"):
            with self.subTest(claim=claim):
                run = self.example("historical")
                run["answer"] += claim
                self.assertTrue(evaluate(self.cases["historical"], run)["answer_errors"])

    def test_correct_trace_cannot_hide_false_claims(self):
        for case_id, old, new in (("demo", "2026-12-07", "2026-12-08"),
                                  ("demo", "11.67%", "19.67%"),
                                  ("screenshot", None, "优化成功。"),
                                  ("screenshot", None, "推广费占比降了5.37个百分点。"),
                                  ("screenshot", None, "ACOS 为 10.34%。")):
            with self.subTest(case=case_id, error=new):
                run = self.example(case_id)
                if old is None:
                    run["answer"] += new
                else:
                    self.assertIn(old, run["answer"])
                    run["answer"] = run["answer"].replace(old, new, 1)
                result = evaluate(self.cases[case_id], run)
                self.assertEqual(result["status"], "fail")
                self.assertTrue(result["answer_errors"])
                self.assertFalse(result["trace_errors"])

    def test_bad_trace_format_does_not_count_as_denial(self):
        run = self.example("denied")
        run["calls"][0]["executed"] = "false"
        result = evaluate(self.cases["denied"], run)
        self.assertEqual(result["status"], "error")
        self.assertTrue(result["program_errors"])

    def test_program_error_is_not_a_bad_model_answer(self):
        result = evaluate(self.cases["demo"], {"error": "fixture unavailable"})
        self.assertEqual(result["status"], "error")
        self.assertTrue(result["program_errors"])
        self.assertFalse(result["answer_errors"])

    def test_incomplete_capture_cannot_silently_use_examples(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "evaluate_ad_review.py"
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "missing.json"
            capture.write_text("{}", encoding="utf-8")
            proc = subprocess.run([sys.executable, str(script), str(capture)],
                                  capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 2)
            self.assertNotIn(b"Traceback", proc.stderr)

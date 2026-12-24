from copy import deepcopy
from datetime import UTC, datetime, timedelta
from unittest import TestCase

from app.services.jd_detail import TASK_QUERY, detail_request


class DetailContractTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 23, tzinfo=UTC)
        self.args = dict(operation="commerce.jd.product.detail", input={"item_id": "123"},
                         idempotency_key="k", max_credits=0, wait_seconds=12, task_query=TASK_QUERY)
        self.quote = dict(
            state="awaiting_approval", plan_version=1,
            billing=dict(authorized_credits=0, reserved_credits=0, settled_credits=0),
            control=dict(idempotency_key="k", plan_digest="d", max_credits=5),
            plan=dict(plan_digest="d", plan_version=1, upper_bound_credits=5,
                      expires_at=(self.now + timedelta(minutes=1)).isoformat(),
                      resolved_scope=dict(platform="jd", max_items=1, pages=1, detail_item_limit=1,
                                          include_details=True, include_replies=False)))

    def build(self, **changes):
        options = dict(item_id="123", approved_digest="d", approved_limit=5, now=self.now)
        return detail_request(self.args, self.quote, **{**options, **changes})

    def test_exact_request(self):
        self.assertEqual(self.build(), dict(self.args, approved_plan_digest="d", max_credits=5))
        self.assertEqual(self.args["max_credits"], 0)

    def test_no_unapproved_change_or_duplicate(self):
        for change in (dict(item_id="456"), dict(approved_digest="x"), dict(approved_limit=4),
                       dict(approved_limit=True), dict(now=self.now + timedelta(minutes=1))):
            with self.assertRaises(ValueError):
                self.build(**change)
        original = deepcopy(self.quote)
        for path, value in [("billing.reserved_credits", 1), ("plan.resolved_scope.pages", 2),
                            ("plan.resolved_scope.platform", "tmall"), ("control.idempotency_key", "x"),
                            ("plan_version", 2), ("state", "finished"), ("plan.upper_bound_credits", 6)]:
            self.quote = deepcopy(original)
            target = self.quote
            *keys, last = path.split(".")
            for key in keys:
                target = target[key]
            target[last] = value
            with self.assertRaises(ValueError):
                self.build()

    def test_receipt_has_no_identifiers_or_unsupported_claims(self):
        from app.services.jd_detail import stale_receipt
        self.quote["task_ref"] = "secret"
        result = deepcopy(self.quote)
        result.update(plan_version=2, progress=dict(total_steps=1, not_started=1),
                      control={"kind": "approval_stale"})
        result["plan"].update(plan_digest="v2", plan_version=2)
        receipt = stale_receipt(self.quote, result)
        self.assertNotIn("secret", str(receipt))
        self.assertFalse(receipt["可证明降价"])
        self.assertEqual(receipt["已扣"], 0)
        for changed in ({"task_ref": "other"}, {"progress": {"not_started": 0}},
                        {"results": [{"price": 10}]}, {"billing": {"settled_credits": 1}}):
            with self.assertRaises(ValueError):
                stale_receipt(self.quote, {**result, **changed})

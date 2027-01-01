"""No database or site persists after reloading the agent on each measured wake."""

import json
import unittest
from copy import deepcopy

from optional.change_end_watch import CASES, REPORT, experiment, opened_card, replay
from optional.woo.change_end import AUDIT, OUT


class EndWatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recorded = json.loads(REPORT.read_bytes())
        cls.store = json.loads(OUT.read_bytes())["stores"]["UTC"]
        cls.histories = [h for run in cls.recorded.values() for h in run.values()]

    def test_durable_replay(self):
        self.assertEqual(experiment(), self.recorded)
        self.assertEqual(len(self.histories), 4)
        for history in self.histories:
            self.assertEqual(set(history), set(CASES))
            for row in history.values():
                self.assertEqual(
                    list(row["decisions"].values()).count("recorded"),
                    int(row["receipt"] is not None),
                )

    def test_completion_never_rewrites_historical_evidence(self):
        for run in self.histories:
            for name, expected in (
                ("sent_extend", 15),
                ("sent_shorten", -15),
                ("sent_cancel", None),
            ):
                row = run[name]
                self.assertEqual(row["receipt"]["end_s"], 0)
                self.assertEqual(row["receipt"]["event"], "wake_initial")
                self.assertEqual(row["decisions"]["corrected"], "inactive")
                self.assertEqual(row["opened_card_end_s"]["corrected"], expected)
                self.assertIsNone(row["opened_card_end_s"]["next_campaign"])
            self.assertEqual(
                run["sent_extend"]["opened_card_end_s"]["old_before_tick"], 15
            )
            self.assertIsNone(
                run["sent_shorten"]["opened_card_end_s"]["short_before_tick"]
            )

    def test_authorization_and_delayed_wake(self):
        for run in self.histories:
            awake = run["awake_fresh"]["receipt"]
            self.assertEqual(awake["total_krw"], 90000)
            self.assertTrue(0 < awake["received_s"] < awake["end_s"] == 15)
            for case in (
                "expired_grant",
                "revoked_grant",
                "over_limit",
                "awake_cached",
                "next_original_only",
            ):
                self.assertIsNone(run[case]["receipt"])
            self.assertEqual(
                run["awake_cached"]["decisions"]["old_before_tick"], "ineligible"
            )
            self.assertEqual(
                run["next_original_only"]["decisions"]["next_campaign"], "scope_blocked"
            )
            self.assertEqual(
                run["next_any_sale"]["receipt"]["event"], "wake_next_campaign"
            )

    def test_scope_does_not_depend_on_stage_name(self):
        store = deepcopy(self.store)
        row = store["stages"]["old_before_tick"]["items"]["END-EXTEND"]
        row["ld_bounds"][0] = row["ld_bounds"][1]
        result = replay(store)["awake_fresh"]
        self.assertEqual(result["decisions"]["old_before_tick"], "scope_blocked")
        self.assertIsNone(result["receipt"])

    def test_card_must_match_item_and_fresh_total(self):
        sku = "END-EXTEND"
        receipt = {"sku": sku, "total": 90000}
        first = self.store["stages"]["initial"]["items"][sku]
        row = self.store["stages"]["corrected"]["items"][sku]
        at = self.store["old"] + 1
        for patch in (
            {"id": 999},
            {"cart_krw": 90001},
            {"store_on_sale": False},
            {"ld_bounds": [None, None]},
        ):
            self.assertIsNone(opened_card(receipt, sku, first, row | patch, at))
        self.assertIsNone(opened_card(receipt, "END-HIGH", first, row, at))

    def test_price_audit_does_not_use_stored_price_as_basket(self):
        report = json.loads(AUDIT.read_bytes())
        self.assertEqual(
            report["summary"]["prices"],
            {
                "before": {"observations": 8, "edit_view_different": 8},
                "after": {"observations": 8, "edit_view_different": 0},
            },
        )
        for store in report["stores"].values():
            for boundary, sku in (
                ("short", "END-SHORTEN"),
                ("old", "END-KEEP"),
                ("extended", "END-EXTEND"),
                ("extended", "END-HIGH"),
            ):
                before = store["stages"][boundary + "_before_tick"]["items"][sku]
                after = store["stages"][boundary + "_after_tick"]["items"][sku]
                self.assertEqual(
                    before["price_audit"],
                    {"edit": 120000 if sku == "END-HIGH" else 100000, "view": 150000},
                )
                self.assertEqual(after["price_audit"], {"edit": 150000, "view": 150000})
                self.assertEqual(before["cart_krw"], 140000)
                self.assertEqual(after["cart_krw"], 140000)

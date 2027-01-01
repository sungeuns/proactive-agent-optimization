import json
import unittest

from optional import catch_beacon_cache as lab


class BeaconCacheTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.FILE.read_bytes())
        self.lookup = {
            (r["c"], r["m"]): r for r in self.data["records"] if not r["rep"]
        }

    def test_all_cases_reverse(self):
        self.assertEqual(len(self.data["records"]), 132)
        self.assertEqual(len(self.lookup), 66)
        totals = lab.verify(self.data)
        self.assertEqual([totals[m]["hits"] for m in lab.MODES], [4, 3, 2, 1, 3, 5])
        self.assertEqual([totals[m]["wrong"] for m in lab.MODES], [2, 0, 2, 0, 0, 0])
        self.assertEqual({v["wanted"] for v in totals.values()}, {6})

    def test_opening_never_reaches_final_with_stale_initial(self):
        for m in ("stored", "final"):
            r = self.lookup["opening", m]
            self.assertEqual(len(r["trace"]), 1)
            self.assertIsNone(r["chosen"])
        self.assertEqual(self.lookup["opening", "validate"]["chosen"]["amount"], 99000)

    def test_stored_response_can_hide_withdrawal(self):
        old = self.lookup["lateWithdraw", "stored"]
        self.assertEqual(old["chosen"]["amount"], 99000)
        self.assertEqual([event[4] for event in old["trace"]], [0, 2])
        checked = self.lookup["lateWithdraw", "final"]
        self.assertEqual(checked["trace"][-1][5:7], [412, '"v1"'])
        self.assertIsNone(checked["chosen"])

    def test_recovery_at_either_boundary(self):
        for c in ("cartBetter", "lateBetter"):
            self.assertIsNone(self.lookup[c, "validate"]["chosen"])
            r = self.lookup[c, "retry"]
            self.assertEqual(r["chosen"]["amount"], 97000)
            self.assertEqual(r["seen"], [1, 2])
            self.assertEqual(sum(event[3] == "/cart" for event in r["trace"]), 2)

    def test_outage_holds(self):
        r = self.lookup["fault", "retry"]
        self.assertEqual(r["trace"][-1][4:6], [3, 503])
        self.assertIsNone(r["chosen"])

    def test_cancel_applies_after_quote(self):
        for m in lab.MODES:
            self.assertIsNone(self.lookup["cancel", m]["chosen"])

    def test_conditional_saves_body_only(self):
        totals = lab.verify(self.data)
        raw, checked = totals["guard"], totals["validate"]
        for field in ("hits", "wrong", "origin", "carts"):
            self.assertEqual(raw[field], checked[field])
        self.assertEqual(
            (raw["bytes"], checked["bytes"], checked["s304"]), (1227, 818, 8)
        )

    def test_reject_changed_trace(self):
        for idx in (5, 6, 7, 8):
            with self.subTest(idx=idx):
                obj = json.loads(lab.FILE.read_bytes())
                obj["records"][-1]["trace"][-1][idx] = "changed"
                with self.assertRaises(ValueError):
                    lab.verify(obj)

    def test_reject_changed_decision(self):
        self.lookup["active", "guard"]["chosen"] = None
        with self.assertRaises(ValueError):
            lab.verify(self.data)

    def test_reject_reordered_or_extended_record(self):
        records = self.data["records"]
        records.reverse()
        with self.assertRaises(ValueError):
            lab.verify(self.data)
        records.reverse()
        self.data["addition"] = {}
        with self.assertRaises(ValueError):
            lab.verify(self.data)

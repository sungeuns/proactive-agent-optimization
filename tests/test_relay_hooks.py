import hashlib
import json
import unittest

from optional.woo.relay_hooks import REPORT, paired, summarize, verify


class TestRelayHooks(unittest.TestCase):
    def setUp(self):
        self.primary = json.loads(REPORT.read_bytes())
        self.repeat = self.primary.pop("supplement")

    def test_pre_supplement_record_is_unchanged(self):
        raw = json.dumps(self.primary, separators=(",", ":")).encode() + b"\n"
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "3fb797126095839bc0cc1dc7ce2ae7b85bef99849eae9e469c7e8b66f58c0b6d",
        )
        self.assertEqual(len(verify(self.repeat)), 25)
        self.assertEqual(len(verify(self.primary)), 25)

    def test_compared_against_every_observation(self):
        result = summarize(self.primary)
        self.assertEqual((result["callbacks"], result["signals"]), (20, 14))
        for lane, count, steps, hits in [
            ("product", 16, 2, 0),
            ("either", 34, 8, 5),
            ("compact", 28, 8, 5),
            ("alarm", 32, 10, 5),
            ("snapshot", 32, 10, 5),
            ("always", 48, 12, 6),
        ]:
            rec = result["comparisons"][lane]
            self.assertEqual((rec["changed_steps"], rec["opportunities"]), (12, 6))
            self.assertEqual(
                (rec["carts"], rec["observed_changes"], rec["hit"]),
                (count, steps, hits),
            )
        extra = paired(self.primary, self.repeat)
        self.assertEqual(
            (
                extra["observed_changes"],
                extra["hit"],
                extra["carts"],
                extra["item_reads"],
            ),
            (12, 6, 36, 7),
        )

    def test_only_after_approval_and_no_private_payloads(self):
        rows = self.primary["rows"]
        self.assertFalse(any(r["hooks"] for r in rows if not r["enabled"]))
        self.assertEqual(rows[18]["hooks"], ["free_shipping", "free_shipping"])
        self.assertIsNone(rows[18]["event"])
        self.assertEqual(rows[19]["event"]["refresh"], ["shipping"])
        rows[19]["event"]["price"] = 100000
        with self.assertRaises(RuntimeError):
            verify(self.primary)

    def test_unapproved_coupon_cannot_send(self):
        row = self.repeat["rows"][2]
        self.assertTrue(row["control"])
        self.assertFalse(row["hint"])
        row["hint"] = True
        with self.assertRaises(RuntimeError):
            paired(self.primary, self.repeat)

    def test_loss_and_periodic_recheck(self):
        result = summarize(self.primary)
        self.assertEqual(
            [r["missing"] for r in result["loss"] if r["hit"] < 5], [7, 8, 11, 13]
        )
        self.assertIsNone(result["loss"][-1]["steps_to_notice"])
        for period, phases in result["phase_replay"].items():
            self.assertEqual(len(phases), period)
            self.assertEqual(sum(k[0] == 6 for k in phases), 1)

    def test_cart_and_gate_mutations(self):
        for idx, key, bad in [
            (4, "enabled", False),
            (27, "hooks", ["item"]),
            (20, "event", None),
            (8, "start", 0),
        ]:
            d = json.loads(REPORT.read_bytes())
            d["rows"][idx][key] = bad
            with self.assertRaises(RuntimeError):
                verify(d)
        self.primary["rows"][14]["carts"][1]["total"] += 1
        with self.assertRaises(RuntimeError):
            verify(self.primary)

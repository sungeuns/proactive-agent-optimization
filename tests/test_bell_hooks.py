import json
import unittest

from optional import bell_hooks as lab
from tools.sale_times import Invalid


class BellHooks(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes())
        self.rows = self.data["phases"]

    def events(self, stage):
        return [e for e, _ in self.rows[stage]["write"]["events"]]

    def test_summary(self):
        a = lab.analyze(self.data)
        self.assertEqual(a, self.data["analysis"])
        self.assertEqual(
            a["totals"], {"steps": 33, "changes": 21, "crossed": 16, "entries": 8}
        )
        for mode, n, k, extra in (
            ("product", 2, 0, 1),
            ("pulse", 8, 2, 2),
            ("filtered", 13, 4, 1),
            ("provider_timer", 17, 6, 1),
        ):
            s = a["signals"][mode]
            self.assertEqual((s["hits"], s["entries"], len(s["extra"])), (n, k, extra))
            self.assertEqual(s["hits"] + len(s["misses"]), 21)
        self.assertEqual(
            a["signals"]["provider_timer"]["misses"],
            ["fee-on", "fee-off", "rate_on", "rate_off"],
        )

    def test_unchanged_writes(self):
        self.assertEqual(self.events("same"), ["validate:flat_rate", "pre:flat_rate"])
        self.assertIn("pre:packing", self.events("same_fee"))
        self.assertNotIn("updated:packing", self.events("same_fee"))
        self.assertIn("updated:packing", self.events("disabled_edit"))
        self.assertNotIn("effective:packing", self.events("disabled_edit"))
        self.assertIn("added:packing", self.events("new"))
        self.assertIn("deleted:packing", self.events("delete"))

    def test_provider_and_clock(self):
        self.assertIn("provider", self.events("announced_on"))
        self.assertNotIn("provider", self.events("announced_repeat"))
        self.assertNotIn("provider", self.events("fee-on"))
        self.assertEqual(self.events("clock"), ["begin", "return"])
        self.assertEqual(
            [
                self.rows[k]["quotes"][0]["values"][-1]
                for k in ("schedule", "clock", "clear")
            ],
            [100000, 102200, 100000],
        )
        self.assertEqual(
            [q["values"][-1] for q in self.rows["dearer"]["quotes"]],
            [97500, 97500, 101000],
        )

    def test_reads_are_not_seller_signals(self):
        for row in self.rows.values():
            for cart in row["quotes"]:
                seq = [e for e, _ in cart["events"]]
                self.assertEqual(seq.count("rates"), 1)
                self.assertEqual(seq.count("after_total"), 1)
                self.assertEqual(seq.count("calc_fees"), 3)
        self.assertEqual(len(self.rows), 34)

    def test_bad_observation_rejected(self):
        self.rows["clock"]["quotes"][0]["values"][3] += 1
        with self.assertRaises(Invalid):
            lab.analyze(self.data)
        self.rows["clock"]["quotes"][0]["values"][3] -= 1
        self.data["due"] = self.rows["clock"]["write"]["returned"]
        with self.assertRaises(Invalid):
            lab.analyze(self.data)

"""Independent scoring of the frozen headless browser observations, no live I/O."""

import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "results/measured/catch-renew-quotepulse-screen.json"
PIN = "80be0755f7bd80682f0f9f37af5c807c24b0b208b6767c46070b01b4fef1bfa4"
PLAN = [0, 4, 5, 5, 0, 16, -9, 6, 4, 9, 2, 14, 0, 19, 1, 1, 5, -15, 4, 13]
# Negative values are restricted to quantity one. This basket contains two.
TOTALS = [289000 - 1920 * max(0, pct) for pct in PLAN]
ENTRIES = {i for i in range(1, len(PLAN)) if TOTALS[i] <= 280000 < TOTALS[i - 1]}
WINDOW_MS = 1500


def observed(samples, key, limit_us):
    """Use Python receipt as the conservative end point, strictly before cut."""
    return {
        i: sample["view"]["seen"][key]
        for i, sample in enumerate(samples)
        if sample["us"][2] < limit_us and key in sample["view"]["seen"]
    }


class Screen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = RECORD.read_bytes()
        cls.record = json.loads(cls.raw)
        cls.shops = cls.record["shops"]

    def test_record(self):
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), PIN)
        script = ROOT / "optional/catch_renew_quotepulse_screen.cjs"
        self.assertEqual(
            self.record["script"], hashlib.sha256(script.read_bytes()).hexdigest()
        )
        self.assertEqual(self.record["browser"], "153.0.8010.12")
        self.assertEqual(self.record["cap"], 280000)
        self.assertEqual(self.record["plan"], PLAN)
        self.assertEqual([s["tables"] for s in self.shops], [False, True])
        for shop in self.shops:
            self.assertEqual(shop["versions"], ["7.2", "11.4.1", "2.6.18", "8.5.4"])
            self.assertEqual(len(shop["samples"]), 20)
        self.assertEqual(sorted(i + 1 for i in ENTRIES), [3, 6, 8, 10, 12, 14, 17, 20])

    def test_carts_and_public_views(self):
        for shop in self.shops:
            shown = shop["tables"]
            changed = []
            previous = None
            for i, s in enumerate(shop["samples"]):
                row = s["row"]
                total = TOTALS[i]
                line = total - 97000
                expected = {
                    "total": total,
                    "steps": [97000 if shown else line, total],
                    "lines": [[2, line // 2, line], [1, 97000, 97000]],
                    "raw": [[6, (line // 2) * 1000000], [6, 97000000000]],
                }
                self.assertEqual(row["cart"], expected)
                self.assertEqual(row["units"], [96000, 97000])
                self.assertEqual(bool(row["surface"]), shown and bool(PLAN[i]))
                if row["surface"]:
                    qty = 1 if PLAN[i] < 0 else 2
                    pct = abs(PLAN[i])
                    self.assertTrue(
                        row["surface"].endswith(
                            f" {qty} {pct}% &#8361;{96000 - 960 * pct:,}"
                        )
                    )
                current = row["html"]
                self.assertEqual("<ins>" in current[0], PLAN[i] < 0)
                if current != previous:
                    changed.append(i + 1)
                    cached = total
                previous = current
                unit = 289000 - 1920 * max(0, -PLAN[i])
                predicted = {"unit": unit, "change": cached, "copy": total}
                if shown:
                    predicted["table"] = total
                self.assertEqual(s["values"], predicted)
            self.assertEqual(changed, [1, 7, 8, 18, 19])

    def test_entry_and_inbox(self):
        for shop in self.shops:
            for i, s in enumerate(shop["samples"]):
                outcome = s["result"]
                self.assertEqual(outcome["rev"], i + 1)
                self.assertEqual(outcome["status"], "confirmed" if i else "baseline")
                self.assertEqual(outcome["entered"], ["local"] if i in ENTRIES else [])
                self.assertEqual(outcome["withdrawn"], [])
                if TOTALS[i] > 280000:
                    self.assertEqual(outcome["inbox"], {})
                else:
                    self.assertEqual(list(outcome["inbox"]), ["local"])
                    item = outcome["inbox"]["local"]
                    self.assertEqual(item["basket_minor"], TOTALS[i])
                    # Quote validity runs from the read, distinct from display expiry.
                    at = item["until"] - 60000
                    self.assertLessEqual(at, s["view"]["stamp"])
                    self.assertGreater(item["until"], s["deadline"])
                    elapsed_ms = at - s["deadline"] + WINDOW_MS
                    self.assertLess(abs(elapsed_ms * 1000 - s["us"][1]), 2000)
                # Repeated in-budget quote at step 4 remains in the inbox only.
                self.assertEqual("agent" in s["show"], i in ENTRIES)

    def test_measurement_and_expiry(self):
        bounds = [
            ([14038, 680783, 697091, 1601774], [16557, 737106, 765275, 1607320]),
            ([14488, 686694, 704061, 1601761], [16924, 812243, 840856, 1606116]),
        ]
        for shop, (low, high) in zip(self.shops, bounds, strict=True):
            stamps = [s["us"] for s in shop["samples"]]
            self.assertEqual(list(map(min, zip(*stamps))), low)
            self.assertEqual(list(map(max, zip(*stamps))), high)
            previous = 0
            for s in shop["samples"]:
                view = s["view"]
                first, read, ack, after = s["us"]
                self.assertTrue(0 < first < read < ack < WINDOW_MS * 1000 < after)
                self.assertGreaterEqual(after, 1600000)
                self.assertEqual(view["foreground"], "visible")
                self.assertEqual(view["seen"], s["show"])
                self.assertLess(view["stamp"], s["deadline"])
                start = s["deadline"] - WINDOW_MS
                self.assertGreater(start, previous)
                previous = s["deadline"]
                # Rounded wall-clock stamp lies close to the monotonic receipt.
                self.assertLess(abs(ack - (view["stamp"] - start) * 1000), 3000)
                self.assertEqual(view["after"], {})

    def test_all_methods_at_each_cutoff(self):
        correct = {i: TOTALS[i] for i in ENTRIES}
        for shop in self.shops:
            samples = shop["samples"]
            expected = {
                "agent": correct,
                "copy": correct,
                "unit": {6: 271720, 17: 260200},
                "change": {7: 277480},
            }
            if shop["tables"]:
                expected["table"] = correct
            for i, s in enumerate(samples):
                self.assertEqual(
                    s["view"]["seen"],
                    {k: seq[i] for k, seq in expected.items() if i in seq},
                )
            for method, predictions in expected.items():
                for ms in (500, 1000, 1500):
                    with self.subTest(shown=shop["tables"], method=method, ms=ms):
                        hits = observed(samples, method, ms * 1000)
                        self.assertEqual(hits, {} if ms == 500 else predictions)
                        valid = sum(
                            i in ENTRIES and TOTALS[i] == value
                            for i, value in hits.items()
                        )
                        n = {"unit": 0, "change": 1}.get(method, 8)
                        self.assertEqual(valid, n if ms >= 1000 else 0)
                        self.assertEqual(
                            len(hits) - valid,
                            2 if ms >= 1000 and method == "unit" else 0,
                        )
            self.assertEqual(
                len(observed(samples, "agent", 750000)), 6 if shop["tables"] else 8
            )
            for i in ENTRIES:
                boundary = samples[i]["us"][2]
                self.assertNotIn(i, observed(samples, "agent", boundary))
                self.assertIn(i, observed(samples, "agent", boundary + 1))

"""Replay each live path, including the first inconclusive laboratory check."""

import json
import unittest

from optional import nativewatch_bounds as bounds
from optional import nativewatch_check as audit
from tools import nativewatch_page as page


class Signals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.primary = audit.report()
        cls.follow = audit.recovery()

    def test_frozen_measurements(self):
        self.assertEqual(self.primary, json.loads(audit.RESULT.read_bytes()))
        self.assertEqual(self.follow, json.loads(audit.RECHECK.read_bytes()))
        self.assertNotEqual(self.primary["kit"], self.follow["kit"])
        self.assertEqual(page.render(), page.PAGE.read_text())
        self.assertIn("connect-src 'none'", page.PAGE.read_text())

    def test_eligibility_and_budget(self):
        rows = self.primary["cases"] | self.follow["cases"]
        self.assertEqual(len(rows), 16)
        for case, x in rows.items():
            self.assertEqual(x["eligible"], case not in ("cancel", "above"))
            self.assertEqual(len(x["methods"]), 8)
            for m, obs in x["methods"].items():
                with self.subTest(case=case, mode=m):
                    self.assertIn(obs["http"], (2, 5))
                    self.assertEqual(obs["http"], 2 + 3 * obs["carts"])
                    if obs["hit"]:
                        self.assertTrue(x["eligible"])
                        self.assertGreaterEqual(obs["visible_ms"], 3000)
                        self.assertGreater(obs["left_ms"], obs["visible_ms"] + 1000)
                    else:
                        self.assertIsNone(obs["first_ms"])
                    self.assertLessEqual(obs["gap_ms"], 100)

    def test_paired_controls(self):
        self.assertEqual(
            {m: t["hit"] for m, t in self.primary["totals"].items()},
            dict(zip(audit.lab.MODES, [6, 6, 4, 2, 7, 7, 8, 10], strict=True)),
        )
        self.assertEqual(self.primary["eligible"], 10)
        strong = bounds.report()
        self.assertEqual(strong, json.loads(bounds.RESULT.read_bytes()))
        self.assertEqual(strong["paired"]["plan"]["active"]["only_this"], ["blind"])
        self.assertEqual(strong["paired"]["active"]["filtered"]["only_this"], [])
        self.assertEqual(strong["paired"]["active"]["filtered"]["only_other"], [])
        self.assertEqual(
            strong["paired"]["plan"]["html"]["only_other"], ["delay", "merged"]
        )
        self.assertEqual(strong["webhooks"], 29)
        windows = list(strong["windows_ms"].values())
        self.assertEqual(
            max(sum(a <= ms <= b for a, b in windows) for ms in range(1000, 30001)),
            strong["instant_check"]["possible"],
        )
        self.assertEqual(strong["seconds"]["possible"], 6)

    def test_queue_controls(self):
        first = self.primary["cases"]
        for key in ("delay", "merged"):
            self.assertFalse(first[key]["methods"]["plan"]["hit"])
        for key, r in self.follow["cases"].items():
            self.assertEqual(
                [x["waiting"] for x in r["probes"]],
                [int(key == "sweep"), int(key != "failed"), 0],
            )
            self.assertEqual(r["methods"]["plan"]["hit"], key != "failed")
            self.assertTrue(r["methods"]["html"]["hit"])
        self.assertEqual(self.follow["cases"]["retry"]["status"], [503, 200, 200])
        self.assertEqual(self.follow["cases"]["failed"]["status"], [503, 200])

    def test_probe_retained(self):
        for case in ("probe-copy", "probe-new"):
            record = audit.record(case)
            self.assertNotIn("began", record["ops"][0])
            with self.assertRaises(ValueError):
                audit.verify(case[6:], record, "different")
        sample = audit.record("probe-new")["lanes"]["html"]["frames"]
        self.assertEqual(
            [v for _, v in sample["states"]], ["blank", "exact", "unknown", "blank"]
        )

    def test_tamper_fails_closed(self):
        for change in (
            lambda r: r["ops"][1]["event"].update(unit=99999),
            lambda r: r["ops"][1]["event"].update(start=0),
            lambda r: r["ops"][2].update(price=111000),
            lambda r: r["ops"][2].update(after=[]),
            lambda r: r["ops"][3].update(accepted=0),
            lambda r: r["lanes"]["instant"]["checks"][-1]["proof"].update(sku="other"),
            lambda r: r["lanes"]["plan"]["events"].pop(),
            lambda r: r["lanes"]["active"]["checks"][1]["private"].pop(),
            lambda r: r["lanes"]["active"].update(frames=r["lanes"]["any"]["frames"]),
            lambda r: r["lanes"]["filtered"].update(closed=r["finish"]),
            lambda r: r["last"]["result"].update(total=100001),
        ):
            row = audit.record("booked")
            change(row)
            with self.assertRaises(ValueError):
                audit.verify("booked", row, self.primary["kit"])
        for change in (
            lambda r: r["sweeps"][1].update(pending=[]),
            lambda r: r["ops"][1].update(response=200),
            lambda r: r["ops"][1].update(failures=0),
            lambda r: r["ops"][2].update(before=[]),
        ):
            row = audit.record("retry")
            change(row)
            with self.assertRaises(ValueError):
                audit.verify("retry", row, self.follow["kit"])

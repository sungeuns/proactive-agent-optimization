"""Recovery opportunities are conditional on timing and on the comparison policy."""

import json
import unittest

from optional import sub_return as lab

D = lab.DAY


class ReturnTest(unittest.TestCase):
    def test_restart_and_exact_price_limit(self):
        series = {1: [(0, 100), (2, 95), (3, 0), (4, 96), (5, 90), (8, 85)]}
        self.assertEqual(
            list(lab.intervals(series, 5)), [(1, [2], 3), (1, [5, 8], lab.END)]
        )
        self.assertEqual(list(lab.intervals(series, 15)), [(1, [8], lab.END)])

    def test_half_open_period_and_repeat_product(self):
        wake = 3 * D
        stop = wake + 7 * D
        spans = [
            (1, [D], wake),  # expired on return
            (2, [D, wake], wake + 1),  # update at return
            (3, [D], wake + D),  # expires exactly at the delayed read
            (3, [stop - 1], lab.END),  # separate event, one product for the week
            (4, [D, stop], lab.END),  # update at right boundary
            (5, [D - 1], lab.END),  # already running before suspension
            (6, [wake], stop),  # new at return
            (7, [stop], lab.END),  # new after follow-up
        ]
        self.assertEqual(
            lab.replay(spans, D, 2 * D),
            {
                "start_day": 1,
                "ended": 1,
                "immediate": 3,
                "listen": 1,
                "daily": 2,
                "new": 2,
                "week_immediate": 4,
                "week_listen": 3,
                "week_daily": 4,
            },
        )
        with self.assertRaises(ValueError):
            lab.replay(spans, lab.END - 7 * D, D)

    def test_full_panel_and_known_11_day_case(self):
        data = json.loads(lab.OUT.read_bytes())
        cost = json.loads((lab.ROOT / "results/sub-cost.json").read_bytes())
        self.assertEqual(data["source"], cost["source"])
        self.assertEqual(
            (data["seed"], data["items"], data["follow_days"]), (lab.SEED, 4096, 7)
        )
        groups = {(p["cut"], p["days"]): p["rows"] for p in data["panels"]}
        self.assertEqual(set(groups), {(c, d) for c in lab.CUTS for d in lab.PAUSES})
        for (_, days), rows in groups.items():
            self.assertEqual([r["start_day"] for r in rows], list(range(29 - days)))
            for r in rows:
                for prefix in ("", "week_"):
                    self.assertTrue(
                        0
                        <= r[prefix + "listen"]
                        <= r[prefix + "daily"]
                        <= r[prefix + "immediate"]
                        <= 4096
                    )
                for name in ("listen", "daily", "immediate"):
                    self.assertTrue(
                        max(r[name], r["new"])
                        <= r["week_" + name]
                        <= r[name] + r["new"]
                    )
        ref = groups[5, 11][14]
        original = cost["pause"]["11"]["opportunities"]
        self.assertEqual(ref["immediate"], original["recoverable"])
        self.assertEqual(ref["ended"], original["ended"])
        self.assertEqual((ref["listen"], ref["daily"]), (18, 347))

    def test_conditional_gain_and_stronger_baselines(self):
        rows = [
            r
            for panel in json.loads(lab.OUT.read_bytes())["panels"]
            for r in panel["rows"]
        ]
        self.assertEqual(len(rows), 282)
        positive = [r for r in rows if r["listen"] > 0]
        self.assertEqual(len(positive), 163)
        self.assertEqual(sum(r["immediate"] >= 10 * r["listen"] for r in positive), 158)
        self.assertTrue(all(0 < r["immediate"] < 10 * r["daily"] for r in rows))
        self.assertTrue(
            all(0 < r["week_immediate"] < 10 * r["week_listen"] for r in rows)
        )
        for prefix, expected in [
            ("", (49258, 588, 46688)),
            ("week_", (200883, 155398, 198820)),
        ]:
            self.assertEqual(
                tuple(
                    sum(r[prefix + k] for r in rows)
                    for k in ("immediate", "listen", "daily")
                ),
                expected,
            )

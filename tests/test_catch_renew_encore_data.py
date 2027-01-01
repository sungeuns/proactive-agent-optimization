"""Cross-check compressed histories against independently enumerated episodes."""

import itertools
import json
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_encore_data as trial


def run_case(prices, step=3, rate=95):
    points = [(d, p) for d, p in enumerate(prices) if p > 0]
    out = trial.empty()
    trial.replay(points, rate, step, out)
    return out


def oracle(prices, step, rate):
    # Group low visits by the final over-budget day, never fill an absent day.
    level = prices[0] * rate // 100
    days = {}
    high = None
    for day, p in enumerate(prices):
        if p > level:
            high = day
        elif high is not None and p > 0:
            days.setdefault(high, 0)
            if day % step == 0:
                days[high] += 1
    counts = list(days.values())
    seen = [n for n in counts if n]
    return (
        int(bool(seen)),
        len(counts) - counts.index(seen[0]) - 1 if seen else 0,
        max(len(seen) - 1, 0),
        sum(seen) - len(seen),
    )


class EncoreDataTests(unittest.TestCase):
    def test_exhaustive_hidden_and_missing(self):
        for path in itertools.product([0, 95, 101], repeat=7):
            for step, rate in itertools.product((2, 3), (95, 100)):
                prices = (100, *path)
                out = run_case(prices, step, rate)
                t = out["all"]
                self.assertEqual(
                    (out["first"], out["later"], t["suffix"], t["same"]),
                    oracle(prices, step, rate),
                )
                self.assertEqual(t["table"], t["suffix"])
                self.assertEqual(t["table_repeat"], 0)

    def test_single_stale_max_and_declining_new_prices(self):
        out = run_case(
            [100, 0, 0, 0, 0, 0, 95, 99, 95, 94, 93, 92, 92, 92, 92, 92, 92, 92, 92], 6
        )
        t = out["all"]
        self.assertEqual((t["new"], t["same"], t["max_repeat"]), (1, 1, 1))
        self.assertEqual((t["dated"], t["last"], t["four"], t["eight"]), (0, 0, 0, 1))
        self.assertEqual(out["complete"]["new"], 1)
        self.assertEqual(out["cost"]["requests"], 1)
        self.assertEqual(out["cost"]["delta"], 10)
        self.assertEqual(out["cost"]["changed"], 5)
        self.assertEqual(out["cost"]["peak"], 2)

    def test_consumed_same_day_high_and_ties(self):
        out = run_case([100, 95, 95, 100, 95, 95, 95], 2)
        self.assertEqual(out["all"]["dated"], 1)
        self.assertEqual(out["all"]["dated_repeat"], 0)
        self.assertEqual(out["cost"]["requests"], 0)
        self.assertEqual(out["kept"], {1: 1, 2: 1})

    def test_unobservable_return(self):
        out = run_case([100, 95, 95, 95, 100, 95, 100, 95, 95, 95], 3)
        self.assertEqual(out["later"], 2)
        self.assertEqual(out["all"]["table"], 1)
        self.assertEqual(out["all"]["last"], 1)

    def test_sparse_visits(self):
        data = trial.matrix({(10, 5): [100, 0, 0, 95, 0, 0, 95]})["95_3"]
        self.assertEqual(data["all"]["same"], 1)
        self.assertEqual(data["complete"]["same"], 0)

    def test_whole_pair_excluded_for_conflicting_day(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for month in ("01", "02", "03"):
                day = f"2024-{month}-01"
                body = f"{day},7,8,1.09\n{day},7,8,1.090\n{day},7,9,0.99\n"
                if month == "03":
                    body += f"{day},7,9,1.99\n"
                (root / f"pricecatcher_2024-{month}.csv").write_text(
                    "date,premise_code,item_code,price\n" + body
                )
            panel, meta = trial.read(root, 1)
            self.assertEqual(set(panel), {(7, 8)})
            self.assertEqual(panel[(7, 8)][31], 109)
            self.assertEqual(meta["excluded"], 1)
            self.assertEqual(sum(s["duplicates"] for s in meta["sources"]), 3)

    def test_pinned_evidence(self):
        self.assertEqual(trial.digest(trial.RESULT), trial.RESULT_HASH)
        data = json.loads(trial.RESULT.read_text())
        trial.verify(data)
        data["q2"]["runs"]["95_7"]["all"]["table"] -= 1
        with self.assertRaises(ValueError):
            trial.verify(data)

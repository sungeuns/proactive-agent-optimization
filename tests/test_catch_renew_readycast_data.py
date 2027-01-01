"""Independent clocks and per-invocation checks for the offline ReadyCast replay."""

import itertools
import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_renew_readycast_data as study


def direct_low(series):
    """Build full state every second, including simultaneous updates."""
    result = []
    for t in range(1 + max(row[-1][0] for row in series)):
        value = min([amount for at, amount in row if at <= t][-1] for row in series)
        if not result or result[-1][1] != value:
            result.append((t, value))
    return result


def explicit(rows, cost, count):
    """Expand duplicate calls in a FIFO; count only the first attempt."""
    free = amount = timely = 0
    for t, _, end, drop in rows:
        for j in range(count):
            free = max(free, t * 1000 + 500) + cost
            if j == 0 and drop and free < end * 1000:
                amount += 1
                timely += free < t * 1000 + 3000
    return amount, timely


class MarketTests(unittest.TestCase):
    def test_minimum_uses_complete_seconds(self):
        for a, b, c, d in itertools.product((90, 100, 110), repeat=4):
            seq = [[(0, 100), (2, a), (3, b)], [(0, 110), (1, 90), (2, c), (3, d)]]
            self.assertEqual(study.low(seq), direct_low(seq))
            self.assertEqual(study.low(seq[:1]), direct_low(seq[:1]))
        self.assertEqual(
            study.low([[(0, 90), (1, 120)], [(0, 110), (1, 90)]]), [(0, 90)]
        )

    def test_must_have_two_areas_or_regions(self):
        series = {
            ("x-az1", "a"): [(0, 100)],
            ("x-az2", "a"): [(0, 120)],
            ("y-az1", "a"): [(0, 90)],
            ("z-az1", "b"): [(0, 60)],
        }
        self.assertEqual(
            list(study.markets(series, "region")), [(("x", "a"), [(0, 100)])]
        )
        self.assertEqual(
            list(study.markets(series, "flexible")), [(("all", "a"), [(0, 90)])]
        )
        self.assertEqual(len(list(study.markets(series, "zone"))), 4)

    def test_closed_intervals_and_censoring(self):
        audit = Counter()
        hist = {"any": Counter(), "one": Counter()}
        events = []
        study.summarize(
            [(0, 1000), (20, 990), (21, 989), (1500, 1100), (1510, 900)],
            audit,
            hist,
            events,
        )
        self.assertEqual(hist["any"], {1: 1, study.CLIP: 1})
        self.assertEqual(hist["one"], {1: 1})
        self.assertEqual(audit["censored"], 1)
        self.assertEqual(
            events,
            [(20, 21, True), (21, 1500, True), (1500, 1510, False), (1510, 0, False)],
        )
        self.assertEqual(
            [study.band(t) for t in (4, 5, 59, 60, 899, 900)],
            ["lt5", "lt60", "lt60", "lt900", "lt900", "long"],
        )


class ClockTests(unittest.TestCase):
    def test_all_integer_phases_exclusive_cutoff(self):
        values = [12, 3, 0, 3, 20, 11]
        network = study.Network(values)
        for period, local, deadline in itertools.product(
            (1, 2, 6, 17), (0, 1, 3, 12), range(36)
        ):
            count = sum(
                wake + value + local < deadline
                for wake in range(period)
                for value in values
            )
            self.assertEqual(network.hits(deadline, period, local), count)

    def test_clipped_long_spans_preserve_risk(self):
        for age in (study.CLIP, 3600, 86400):
            table = study.opportunities({age: 3}, [235, 5845])
            self.assertEqual(table["long"]["hits"]["900000"], [6 * 900000] * 5)
        network = study.Network([250])
        self.assertEqual(network.hits(500, 1, 250), 0)
        self.assertEqual(network.hits(501, 1, 250), 1)

    def test_duplicate_work_does_not_duplicate_alerts(self):
        rows = [
            (5, 0, 15, True),
            (5, 1, 0, False),
            (5, 2, 12, True),
            (6, 2, 15, True),
            (15, 0, 20, True),
        ]
        jobs = study.schedule(rows, "immediate")
        for t in study.QUEUE_MS:
            for method, n in (("once", 1), ("repeat8", 8), ("repeat64", 64)):
                table = study.run_queue(jobs, method, t)
                self.assertEqual((table["price"], table["fresh"]), explicit(rows, t, n))
                self.assertEqual(table["calls"], len(rows) * n)

    def test_only_simultaneous_positions_share_a_board(self):
        rows = [
            (1, 0, 15, True),
            (1, 63, 15, True),
            (1, 64, 15, True),
            (2, 2, 15, True),
        ]
        jobs = study.schedule(rows, "immediate")
        result = study.run_queue(jobs, "batch", 600)
        self.assertEqual(result["calls"], 3)
        self.assertEqual(result["fresh"], 4)

    def test_expired_work_can_block_new_work(self):
        rows = [(t, 0, 0, False) for t in range(1, 8)] + [(59, 1, 200, True)]
        jobs = study.schedule(rows, "minute")
        fifo = study.run_queue(jobs, "batch", 600)
        skipped = study.run_queue(jobs, "skip", 600)
        self.assertEqual((fifo["wait"], skipped["wait"]), (1, 0))
        self.assertEqual((fifo["calls"], skipped["calls"]), (8, 1))

    def test_reissued_quote_does_not_reset_original_alert(self):
        rows = [(1, 0, 65, True), (2, 3, 58, True), (59, 2, 62, True)]
        self.assertEqual(
            study.refresh(rows, 600),
            {"calls": 1, "valid": 2, "minute": 1, "original": 1},
        )
        self.assertEqual(study.refresh([(58, 1, 61, True)], 500)["valid"], 0)
        self.assertEqual(study.refresh([(58, 1, 65, True)], 500)["original"], 0)


class SavedResultsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.read()

    def test_preserved_negative_result(self):
        counts = study.total(self.doc, ["region", "audit"])
        self.assertEqual(counts["events"], 347335)
        for month in self.doc["months"].values():
            region = month["region"]
            for b in study.BANDS:
                part = region["any"][b]
                self.assertEqual(
                    part["hits"]["1"],
                    [part["n"] * self.doc["network"]["timed"]] * len(study.LOCAL),
                )
            self.assertEqual(
                region["queue"]["64"]["immediate"]["once"]["600"]["fresh"],
                region["audit"]["events"],
            )

    def test_screen_and_queue_totals(self):
        for width in ("64", "region"):
            queue = study.total(self.doc, ["region", "queue", width, "refresh", "600"])
            self.assertEqual(queue["valid"], 347333)
        self.assertEqual(
            self.doc["measured"]["3000"]["1"], [14953, 14950, 14944, 14919, 14878]
        )

    def test_published_counts(self):
        report = study.PLAN.with_name("catch-renew-readycast-data.ko.md").read_text()
        for name, label in (
            ("zone", "가용 영역 고정"),
            ("region", "같은 지역 최저가"),
            ("flexible", "지역 이동 허용 최저가"),
        ):
            audit = study.total(self.doc, [name, "audit"])
            bands = [
                sum(v[name]["any"][b]["n"] for v in self.doc["months"].values())
                for b in study.BANDS
            ]
            values = [*bands, audit["events"], audit["censored"]]
            self.assertIn(
                f"| {label} | " + " | ".join(f"{n:,}" for n in values) + " |", report
            )
        for t in study.QUEUE_MS:
            c = study.total(self.doc, ["region", "queue", "64", "refresh", str(t)])
            self.assertIn(
                f"| {t}ms | {c['calls']:,} | {c['valid']:,} | {c['minute']:,} | {c['original']:,} |",
                report,
            )
        n = self.doc["network"]["timed"]
        for p in study.WAKES:
            rows = self.doc["measured"]["3000"][str(p)]
            self.assertIn(" | ".join(f"{100 * v / (p * n):.4f}%" for v in rows), report)

    def test_changed_saved_counter_rejected(self):
        wrong = deepcopy(self.doc)
        wrong["months"]["2025-11"]["region"]["queue"]["64"]["minute"]["once"]["600"][
            "wait"
        ] += 1
        with self.assertRaises(ValueError):
            study.verify(wrong)


if __name__ == "__main__":
    unittest.main()

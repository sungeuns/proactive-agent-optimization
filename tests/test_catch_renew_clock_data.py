import unittest
from collections import Counter
from datetime import date, timedelta
from itertools import permutations

from optional import catch_renew_clock_data as lab


class RetailDeadlines(unittest.TestCase):
    def test_same_date_distinct_hours(self):
        batch = {"A": (1, 150), "B": (1, 61), "C": (2, lab.DAY + 1)}
        self.assertEqual(lab.orders(batch)["calendar"], ["A", "B", "C"])
        self.assertEqual(lab.orders(batch)["timed"], ["B", "A", "C"])
        self.assertEqual(lab.score(batch)["sameDayDifferentHour"], 1)

    def test_equal_ends_cannot_gain(self):
        batch = {str(i): (1, lab.DAY) for i in range(50)}
        results = lab.score(batch)
        for key in lab.ARMS:
            self.assertEqual(results[f"{key}_10_last60"], 5)
            self.assertEqual(results[f"{key}_60_last60"], 0)
            self.assertEqual(results[f"{key}_1_noon"], 50)
            self.assertEqual(results[f"{key}_1_sum"], 50 * lab.DAY - 1275)

    def test_midnight_exclusive_and_inclusive(self):
        d = date(2026, 11, 15)
        self.assertEqual(lab.cutoff(d, d, None, "first"), 0)
        self.assertEqual(lab.cutoff(d, d, None, "backlogInclusive"), lab.DAY)
        self.assertEqual(lab.cutoff(d, d, lab.DAY - 1, "backlogInclusive"), lab.DAY - 1)
        self.assertEqual(lab.cutoff(d, d + timedelta(days=1), 0, "backlog"), lab.DAY)

    def test_one_watch_one_first(self):
        k = ("shop", "branch", "one")
        base = {k: 1000}
        day = date(2026, 10, 5)
        old = day - timedelta(days=1)
        next_day = day + timedelta(days=1)
        seen = set()
        for price, started, end, hour, amount in [
            (1100, day, next_day, None, 0),
            (1000, day, next_day, None, 0),
            (900, old, next_day, None, 0),
            (900, day, day, None, 0),
            (900, day, day, 0, 0),
            (900, day, day, lab.DAY - 1, 1),
            (900, day, next_day, None, 0),
        ]:
            covered, _ = lab.first_events(
                {k: {(price, "ad", started, end, hour)}}, base, day, old, seen, "first"
            )
            self.assertEqual(covered["offers"], amount)
        sale = {k: {(900, "ad", day, next_day, None)}}
        for _ in range(2):
            counts, _ = lab.first_events(sale, base, day, old, seen, "backlog")
            self.assertEqual(counts["offers"], 1)
        sale[k].add((800, "other", day, next_day, None))
        counts, _ = lab.first_events(sale, base, day, old, seen, "backlog")
        self.assertEqual([counts["offers"], counts["ambiguous"]], [0, 1])

    def test_cross_check_integer_wake_sum(self):
        batch = {"A": (1, lab.DAY - 1), "C": (2, lab.DAY + 10), "B": (1, 65)}
        got = lab.score(batch)
        for key, order in lab.orders(batch).items():
            for tick in lab.PACES:
                due = [batch[k][1] for k in order]
                total = sum(
                    t + i * tick < end
                    for i, end in enumerate(due, 1)
                    for t in range(lab.DAY)
                )
                self.assertEqual(got[f"{key}_{tick}_sum"], total)

    def test_fifo_tie_reversal(self):
        hits = Counter()
        for values in permutations((lab.DAY - 49, lab.DAY - 39, lab.DAY + 1)):
            batch = {str(i): (2 if v > lab.DAY else 1, v) for i, v in enumerate(values)}
            counts = lab.score(batch)
            for key in lab.ARMS:
                hits[key] += counts[f"{key}_10_last60"]
        self.assertEqual(hits["timed"], 18)
        self.assertEqual(hits["sku"], hits["reverse"])
        self.assertGreater(hits["timed"], hits["calendar"])

    def test_retained_sources_and_totals(self):
        obj = lab.audit(lab.OUT.read_bytes())
        self.assertEqual(obj["all"]["watches"], 153350)
        self.assertEqual(obj["all"]["panels"], 102)
        self.assertEqual(obj["all"]["shops"], 393)
        obj["series"]["netiv_new"]["runs"]["first"]["offers"] += 1
        with self.assertRaises(ValueError):
            lab.check_rollup(obj)
        with self.assertRaises(ValueError):
            lab.audit(lab.OUT.read_bytes() + b" ")

    def test_partitioning_uses_only_keys_at_signup(self):
        keys = [("shop", code, str(i)) for i in range(61) for code in ("one", "two")]
        groups = lab.group_of(keys)
        self.assertEqual(lab.group_of(reversed(keys)), groups)
        self.assertEqual(lab.group_of(dict.fromkeys(keys, 1)), groups)
        for name in ["one", "two"]:
            part = Counter(groups[k] for k in keys if k[1] == name)
            self.assertEqual(part, {0: 20, 1: 20, 2: 20, 3: 1})
        batch = {
            ("shop", name): {str(i): (1, lab.DAY) for i in range(61)}
            for name in ("one", "two")
        }
        smaller = lab.personal(batch, groups)
        self.assertEqual(len(smaller), 8)
        self.assertEqual(sum(map(len, smaller.values())), 122)
        self.assertLessEqual(max(map(len, smaller.values())), 20)

    def test_clock_fields(self):
        capture = lab.Capture()
        row = {"chainid": "X", "storeid": "A", "promotionid": "1", "promotionitems": ""}
        for i, (txt, category) in enumerate(
            [
                ("00:00:00.000", "midnight"),
                ("''", "missing"),
                ("23:59:59", "last"),
                ("12:00:00", "intraday"),
            ]
        ):
            capture.add({**row, "promotionendhour": txt, "promotionid": str(i)})
            self.assertEqual(lab.hour_code(capture.hours["X", "A", str(i)]), category)
        capture.clear()
        self.assertFalse(capture.hours)
        for tag in ["25:30:00", "01:01:01.231"]:
            with self.assertRaises(ValueError):
                capture.add({**row, "promotionendhour": tag})

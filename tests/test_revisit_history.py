import copy
import itertools
import json
import unittest
from collections import Counter
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from unittest.mock import patch

from optional import revisit_history as r


def replay(seq, mode="clean", per_day=1):
    line = (100, 90, *seq)
    return r.decide(r.readings(line, 1, mode), 90, 1, 90, per_day)


class RevisitHistoryTest(unittest.TestCase):
    def test_entire_small_alphabet(self):
        # Check every trajectory against a direct existential condition.
        for tail in itertools.product((0, 80, 90, 91), repeat=6):
            decisions = replay(tail)
            eligible = [i for i, p in enumerate(tail) if 0 < p <= 90]
            fresh = [i + 2 for i in eligible if 91 in tail[:i]]
            twice = [
                i + 2
                for i in eligible
                if any(a == b == 91 for a, b in itertools.pairwise(tail[:i]))
            ]
            self.assertEqual(decisions.get("fresh"), min(fresh, default=None))
            self.assertEqual(decisions.get("two_fresh"), min(twice, default=None))
            self.assertNotIn("once", decisions)
            self.assertTrue(all(t - 2 in eligible for t in decisions.values()))

    def test_gap_neither_arms_nor_erases_verified_exit(self):
        self.assertNotIn("fresh", replay([0, 90, 0, 89]))
        a = replay([0, 90, 91, 0, 90])
        self.assertEqual(a["gap"], 3)
        self.assertEqual(a["fresh"], 6)
        self.assertNotIn("two_fresh", replay([91, 0, 99, 90]))
        self.assertEqual(replay([91, 99, 0, 90])["two_fresh"], 5)

    def test_no_turn_from_a_reprice_inside_cap(self):
        decisions = replay([89, 84, 91, 90, 90])
        self.assertEqual(decisions["cheaper"], 2)
        self.assertEqual(decisions["fresh"], 5)
        self.assertNotIn("fresh_cheaper", decisions)
        self.assertEqual(decisions["two_low"], 6)
        self.assertEqual(
            r.reference([100, 90, 0, 88, 92, 91, 90, 91, 90], 90), [1, 6, 8]
        )

    def test_identical_old_high_is_not_two_fresh_confirmations(self):
        stale = replay([90, 90, 90], "old2")
        self.assertEqual(stale["blind"], 4)
        self.assertEqual(stale["two_blind"], 4)
        self.assertNotIn("fresh", stale)
        self.assertNotIn("two_fresh", stale)
        self.assertEqual(replay([91, 90], "gap1").get("fresh"), None)

    def test_hidden_rise_cannot_be_credited_to_reader(self):
        result = r.evaluate({(100, 90, 95, 90): 3}, 1, 90)
        row = result["outcomes"]["old1"]["blind"]
        self.assertEqual(row["exact"], 3)
        self.assertEqual(row["unsupported"], 3)
        self.assertEqual(row["first_again"], 0)
        self.assertEqual(result["outcomes"]["old1"]["fresh"]["sent"], 0)
        r.verify(result, 3, 1)

    def test_independent_budget_and_failure_counts(self):
        panel = r.evaluate(
            {(100, 90, 0, 90, 99, 90): 2, (100, 90, 0, 90, 90, 90): 1}, 1, 90
        )
        clean = panel["outcomes"]["clean"]
        self.assertEqual(clean["gap"]["first_again"], 3)
        self.assertEqual(clean["gap"]["preempted"], 2)
        self.assertEqual(clean["fresh"]["exact"], 2)
        self.assertEqual(clean["once"]["sent"], 0)
        self.assertEqual(panel["limits"]["3"], {"slots": 9, "second": 0, "censored": 0})
        self.assertEqual(
            panel["limits"]["7"], {"slots": 12, "second": 2, "censored": 1}
        )
        self.assertEqual(panel["history"]["next_end"], 2)
        self.assertEqual(panel["outcomes"]["flat"]["fresh"]["sent"], 0)
        r.verify(panel, 5, 1)

    def test_timing_and_later_episodes(self):
        a = replay([91] + [90] * 30, per_day=4)
        self.assertEqual(a["wait3"], 13)
        self.assertEqual(a["wait7"], 29)
        panel = r.evaluate({(100, 90, 91, 90, 92, 93, 90): 1}, 1, 90)
        self.assertEqual(panel["history"]["returns"], 2)
        self.assertEqual(panel["outcomes"]["clean"]["two_fresh"]["later"], 1)
        self.assertEqual(panel["outcomes"]["clean"]["fresh"]["sent"], 1)

    def test_bounded_eligibility_and_no_lookahead(self):
        early = replay([91, 90])
        for ending in ((0, 90), (91, 89), (92, 92, 90)):
            later = replay([91, 90, *ending])
            self.assertEqual({k: later[k] for k in early}, early)
        self.assertEqual(r.reference((100, 0, 91, 0), 90), [])
        panel = r.evaluate({(101, 91, 90, 91, 90): 1}, 1, 90)
        self.assertEqual(panel["history"]["first"], 1)
        self.assertEqual(panel["history"]["second"], 1)
        self.assertEqual(panel["history"]["post_first_slots"], 2)

    def test_aggregate_calendar_counts_unique_product_days_only(self):
        rows = Counter(
            {
                ("2019-Oct", 456, 26, 27): 5,
                ("2019-Oct", 456, 11, 27): 3,
                ("2019-Oct", 124, 27, None): 1,
            }
        )
        data = r.calendar_stats(rows)
        self.assertEqual(data["second"]["distinct_by_day"], {"2019-10-28": 1})
        self.assertEqual(data["second"]["peak_product_day"], 8)
        self.assertEqual(data["cohorts"]["2019-Oct"]["early_first_returned"], 8)
        self.assertEqual(data["cohorts"]["2019-Oct"]["within_week"], 5)
        self.assertNotIn("456", json.dumps(data))

    def test_published_numbers_and_mutations(self):
        records = json.loads(r.REPORT.read_bytes())
        retail = json.loads(r.RETAIL.read_bytes())
        dates = json.loads(r.DATES.read_bytes())
        r.validate(records, retail)
        r.validate_dates(retail, dates)
        for path in [
            ("history", "second"),
            ("limits", "7", "slots"),
            ("outcomes", "clean", "gap", "preempted"),
            ("outcomes", "old2", "two_blind", "first_again"),
            ("outcomes", "old1", "fresh", "exact"),
        ]:
            copy_records = copy.deepcopy(records)
            node = copy_records["field"]
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] += 1 if path[-1] != "slots" else 5000000
            with self.assertRaises(ValueError):
                r.validate(copy_records, retail)
        dates["extended"]["cohorts"]["2019-Oct"]["first"] += 1
        with self.assertRaises(ValueError):
            r.validate_dates(retail, dates)

    def test_all_missing_and_no_first_control(self):
        panel = r.evaluate({(100, 0, 0, 0): 2, (100, 0, 100, 95): 4}, 1, 90)
        r.verify(panel, 3, 1)
        self.assertEqual(panel["history"]["enrolled"], 6)
        self.assertEqual(panel["history"]["known"], 8)
        self.assertFalse(any(panel["outcomes"]["clean"].values()))
        for line in ((), (100,), (0, 100), (100, -1)):
            with self.assertRaises(ValueError):
                r.evaluate({line: 1}, 1, 90)
        for pct in (0, 100):
            with self.assertRaises(ValueError):
                r.evaluate({(100, 90): 1}, 1, pct)

    def test_monthly_enrollment_disagreement_and_boundary(self):
        lines = [r.lead.pool.HEADER]

        def add(day, sku, price, owner, kind="view", hour=1):
            stamp = f"2019-10-{day:02} {hour:02}:00:00 UTC"
            lines.append(f"{stamp},{kind},{sku},0,x,x,{price},{owner},x")

        for day in (1, 10):
            for owner in (1, 2):
                add(day, 100, 19, owner)
            add(day, 200, 20, 3)
        add(10, 100, 19, 2, kind="purchase")
        add(11, 200, 20, 3, kind="purchase")
        add(11, 100, 11, 1)
        add(11, 100, 14, 1, hour=2)
        add(12, 100, 13, 1)
        add(12, 100, 15, 1)
        raw = "\n".join(lines)
        with (
            patch.object(r.Path, "open", return_value=BytesIO(raw.encode())),
            patch.object(r.gzip, "open", return_value=StringIO(raw)),
            patch.dict(
                r.lead.board.MONTHS,
                {"2019-Oct": r.hashlib.sha256(raw.encode()).hexdigest()},
            ),
        ):
            bases, days, last = r.month_series(r.Path("."), "2019-Oct", 31)
        self.assertEqual(bases, {(100, 2150): 1, (200, 2000): 1})
        self.assertEqual(days[10][100], 0)
        self.assertEqual(last[10][100], 1400)
        self.assertEqual(last[11][100], 0)

    def test_offline_cli(self):
        with (
            patch("sys.argv", ["revisit_history"]),
            redirect_stdout(StringIO()) as output,
        ):
            r.main()
        self.assertIn("online first 143 second 58", output.getvalue())
        self.assertIn("field first 40100 second 16984", output.getvalue())

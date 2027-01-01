"""Synthetic checks for local rechecks on a paired-screen host."""

import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_window_pair_pace as pace
from optional import lantern_latch_pulse_gap_window_pair_pending as trial


def clock(start, n):
    return [[(86400 * day + start + i) * 1000 for i in range(n)] for day in range(7)]


def run(edits, first=3600, second=7200, n=1):
    opening, caps, bounds = [90] * n, [80] * n, [(78, 82)] * n
    paths = pace.b.history(edits, caps, opening)
    raw = [(t * 1000, i, b, a) for t, i, b, a in edits]
    frames = pace.EVENTS["0"](raw, paths, bounds, caps)
    return trial.pending_stream(
        frames, clock(first, n), clock(second, n), paths, bounds, caps
    )


class Pending(unittest.TestCase):
    def test_expiry_is_exclusive_and_costs_a_write(self):
        # First usable screen at 25,200 seconds. Application takes 5 seconds.
        for request, expected in [(14394, 0), (14395, 0), (14396, 1)]:
            public, pending, writes, fresh = run([(request, 0, 90, 80)])
            self.assertEqual((public, writes, fresh), ([], 1, expected))
            self.assertEqual(len(pending), expected)

    def test_recheck_reads_new_total_and_does_not_borrow_a_group_flag(self):
        # Item 1 shares this group and has a price path, but no public drop.
        edits = [(22000, 0, 90, 80), (23000, 1, 90, 87), (24000, 0, 80, 88)]
        public, pending, writes, fresh = run(edits, n=10)
        self.assertEqual((public, writes, fresh), ([], 1, 1))
        self.assertEqual(pending, [(25200000, 0, 0, 88, 25205000, None, 0, False)])

    def test_new_drop_renews_only_one_recheck_on_backup(self):
        edits = [(8000, 0, 90, 80), (9000, 0, 80, 90), (20000, 0, 90, 79)]
        public, pending, writes, fresh = run(edits, first=7200, second=3600)
        self.assertEqual((public, writes, fresh), ([], 2, 1))
        self.assertEqual(
            pending, [(25200000, 0, 0, 79, 25205000, 20005000, 20000, True)]
        )

    def test_short_promise_even_with_a_connected_route(self):
        # Backup remains available until second 25,000. The initial 4-second
        # promise is too short. The next edit does not re-enter this budget.
        edits = [(24595, 0, 90, 80), (24599, 0, 80, 79)]
        public, pending, writes, fresh = run(edits, second=25000)
        self.assertEqual((writes, fresh), (1, 1))
        self.assertEqual(pending[0][3:7], (79, 25205000, 24600000, 24595))
        stats, _ = pace.pair.score(sorted(public + pending), [80], [90], {}, set())
        self.assertEqual((stats["attempts"], stats["return_attempts"]), (1, 1))

    def test_retry_cutoff_matches_submission_guard_to_the_millisecond(self):
        at = 24600000
        paths = pace.b.history([(24595, 0, 90, 80)], [80], [90])
        for duration in (4629, 4630, 4631, 5000):
            frames = [(at, 1, [(0, 80, at + duration, at, 24595)])]
            public, _, writes, fresh = trial.pending_stream(
                frames, clock(3600, 1), clock(25000, 1), paths, [(78, 82)], [80]
            )
            stats, _ = pace.pair.score(public, [80], [90], {}, set())
            self.assertEqual(writes, int(duration <= 4630))
            self.assertEqual(writes, stats["blocked"])
            self.assertEqual(fresh, writes)

    def test_return_precedes_same_tick_release_and_does_not_double_claim(self):
        # A short promise at the instant of return cannot trigger that return.
        edit = [(25195, 0, 90, 80), (25199, 0, 80, 79)]
        _, pending, writes, fresh = run(edit)
        self.assertEqual((pending, writes, fresh), ([], 1, 0))
        # An earlier marker can trigger a fresh read of the just-applied edit.
        edits = [(22000, 0, 90, 80), (23000, 0, 80, 90), (25195, 0, 90, 79)]
        public, pending, writes, fresh = run(edits)
        self.assertEqual((writes, fresh), (1, 1))
        self.assertEqual(pending[0][3:], public[0][3:])
        stats, _ = pace.pair.score(sorted(public + pending), [80], [90], {}, set())
        self.assertEqual((stats["attempts"], stats["return_attempts"]), (1, 1))

    def test_marker_does_not_depend_on_private_cap_match(self):
        for price in (78, 80, 82):
            _, pending, writes, fresh = run([(22000, 0, 90, price)])
            self.assertEqual((writes, fresh), (1, 1))
            self.assertEqual(pending[0][5] is not None, price <= 80)

    def test_pinned_opportunities_and_publication_sensitivity(self):
        doc = trial.read()
        counts = {
            "diesel": (25082, 24439.5),
            "SP95": (7345, 7161),
            "spot": (77903, 76343),
        }
        for fuel, periods in trial.SETS.items():
            row = trial.totals(doc, fuel)
            self.assertEqual(
                (row["target"], row["summary"]["strict"]["median"]), counts[fuel]
            )
            self.assertEqual(row["pass"][100][10], 0)
            runs = 1 if fuel == "spot" else 32
            self.assertEqual(row["pass"][10][10], runs)
            self.assertEqual(row["pass"][100][5], 0 if fuel == "spot" else 32)
            for y in periods:
                annual = trial.totals(doc, fuel, [y])
                for run in annual["runs"].values():
                    self.assertEqual((run["gained"], run["lost"]), (0, 0))
                    self.assertLessEqual(run["fresh"], run["full_fresh"])
                    self.assertEqual(
                        run["scan"] - run["cost10"], run["checks"] - run["fresh"]
                    )
                    self.assertEqual(
                        run["cost10"] - run["cost5"],
                        annual["deliveries"]["10"] - annual["deliveries"]["5"],
                    )
            if fuel != "spot":
                extra = [
                    r["cost5"] + row["releases"]
                    for k, r in row["runs"].items()
                    if k != "0"
                ]
                self.assertEqual(
                    sum(100 * n <= row["hourly"] for n in extra),
                    32 if fuel == "SP95" else 0,
                )
                self.assertFalse(
                    all(
                        trial.totals(doc, fuel, [y])["pass"][100][5] > 0
                        for y in periods
                    )
                )

    def test_scan_against_explicit_intervals(self):
        # Brute force a single price drop around each edge of both windows.
        starts = (3600, 7200, 25199, 25200, 30000)
        for a, b in product(starts, repeat=2):
            end = min(a, b) + 21600
            edges = (a, b, a + 21600, b + 21600, end - 10800)
            for at in {t + offset for t in edges for offset in (-2, -1, 0, 1)}:
                public, pending, writes, fresh = run([(at - 5, 0, 90, 80)], a, b)
                usable = [at + 1 < start or at >= start + 21600 for start in (a, b)]
                missed = not any(usable)
                retry = missed and max(a, b) < end and at < end < at + 10800
                self.assertEqual(
                    (len(public), len(pending), writes, fresh),
                    (int(not missed), int(retry), int(missed), int(retry)),
                    (a, b, at),
                )
                if public:
                    self.assertEqual(public[0][-1], not usable[0])
                if pending:
                    self.assertEqual(pending[0][-1], b < a)

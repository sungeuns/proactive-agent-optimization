"""Compare sparse accounting against direct snapshots and explicit episode IDs."""

import unittest
from copy import deepcopy
from itertools import product

from optional import lantern_latch_pulse_gap_poll as study

D, W = 86400, 604800


def naive(paths, caps, ticks):
    """Walk each individual observation; identify new in-cap runs directly."""
    now = [p[0][1] for p in paths]
    version = updates = roundtrips = 0
    entered = [None] * len(paths)
    previous = now.copy()
    current = set()
    history = set()
    for tick in ticks:
        for k, (path, cap) in enumerate(zip(paths, caps, strict=True)):
            for at, price in path:
                if not version < at <= tick:
                    continue
                if now[k] > cap >= price:
                    entered[k] = (k, at)
                elif price > cap:
                    entered[k] = None
                now[k] = price
            if entered[k] is not None:
                history.add(entered[k])
                if previous[k] > cap:
                    current.add(entered[k])
        if any(version < t <= tick for path in paths for t, _ in path):
            updates += 1
            roundtrips += now == previous
        previous = now.copy()
        version = tick
    at_close = set(entered) - {None}
    return (len(current & at_close), len(current - at_close), history - at_close), (
        updates,
        roundtrips,
    )


def group(paths, week=0):
    panel = study.blank()
    study.group_week(panel, paths, [100] * len(paths), week)
    return panel


class Poll(unittest.TestCase):
    def test_exhaustive_six_times_against_direct_price_and_identity_oracle(self):
        times = (0, 1, 2, 5, 7, W)
        for prices in product((99, 100, 101), repeat=6):
            path = [
                (t, p)
                for i, (t, p) in enumerate(zip(times, prices, strict=True))
                if not i or p != prices[i - 1]
            ]
            paths = [path, [(0, 101), (2, 100), (5, 101), (7, 100)]]
            edits, episodes, _ = study.signals(study.blank(), paths, [100, 100], 0)
            for ticks in ((W,), (1, 3, 6, W), (2, 5, 7, W)):
                truth, traffic = naive(paths, [100, 100], ticks)
                self.assertEqual(study.hits(episodes, ticks), truth)
                self.assertEqual(study.traffic(edits, ticks), traffic)

    def test_polling_ties_and_roundtrip_hidden_from_current(self):
        panel = group([[(0, 99), (1, 101), (3600, 99), (W, 101)]])
        row = panel["rows"]["60-ok-aligned"]
        self.assertEqual((row["current_ended"], row["history_ended"]), (0, 1))
        self.assertEqual(
            (row["requests"], row["updated"], row["roundtrips"]), (168, 2, 1)
        )
        at_close = group([[(0, 99), (W - 1, 101), (W, 100)]])
        self.assertEqual(at_close["counts"]["close"], 1)
        self.assertEqual(at_close["rows"]["60-ok-aligned"]["current_close"], 0)

    def test_version_changes_are_per_catalog_and_distinguish_cash_offsets(self):
        # Opposite edits across two items are not a catalog returning to its old prices.
        edits = [(1, 0, 3), (2, 1, -3), (4, 0, -2), (5, 0, 2)]
        self.assertEqual(study.traffic(edits, [3, 5, W]), (2, 1))
        self.assertEqual(study.traffic(edits, [5, W]), (1, 0))

    def test_weekly_reset_close_is_not_lost_or_double_counted(self):
        for m, loss, phase in study.CLOCKS:
            n, ticks = study.schedule(0, m, loss, phase)
            self.assertEqual(n, W // (m * 60) + int(phase))
            self.assertEqual(ticks[-1], W)
            self.assertEqual(tuple(sorted(set(ticks))), ticks)
            self.assertGreater(ticks[0], 0)
            if loss:
                self.assertFalse(any(2 * D <= t < 3 * D for t in ticks))
            else:
                self.assertEqual(n, len(ticks))
        self.assertEqual(study.schedule(0, 60, True)[0], 168)
        self.assertEqual(len(study.schedule(0, 60, True)[1]), 144)
        self.assertEqual(study.schedule(0, 60, False, True)[1][0], 1800)

    def test_lost_day_does_not_advance_version_or_lose_later_reentry(self):
        path = [
            (0, 99),
            (2 * D, 101),
            (2 * D + 3600, 99),
            (2 * D + 7200, 101),
            (3 * D, 99),
        ]
        panel = group([path])
        held = panel["rows"]["60-outage-aligned"]
        self.assertEqual(
            (held["failed"], held["updated"], held["roundtrips"]), (24, 1, 1)
        )
        self.assertEqual((held["current_close"], held["history_ended"]), (0, 0))
        self.assertEqual(panel["counts"]["close"], 1)
        clean = panel["rows"]["60-ok-aligned"]
        self.assertEqual((clean["current_close"], clean["history_ended"]), (1, 1))

    def test_stale_arrival_can_rescue_a_different_short_run(self):
        path = [(0, 101), (1, 99), (2, 101), (21601, 100), (21602, 101)]
        panel = group([path])
        row = panel["rows"]["60-ok-aligned"]
        self.assertEqual(panel["counts"]["ended"], 2)
        self.assertEqual(row["history_ended"], 0)
        self.assertEqual(row["guard"], 1)
        self.assertEqual(panel["push"]["guard"]["wakes"], 2)

    def test_combined_observation_only_counts_once(self):
        panel = group([[(0, 110), (1, 99), (8 * 3600, 110)]])
        row = panel["rows"]["60-ok-aligned"]
        self.assertEqual(row["history_ended"], 1)
        self.assertEqual(panel["push"]["guard"]["recovered"], 1)
        self.assertEqual(row["guard"], 0)
        self.assertEqual(panel["rows"]["1440-ok-aligned"]["guard"], 1)

    def test_historical_totals_and_consistency(self):
        doc = study.read()
        r = study.totals(doc)
        self.assertEqual(
            (r["stations"], r["catalogs"], r["episodes"], r["ended"]),
            (13083, 656, 29130, 7526),
        )
        self.assertEqual(
            (r["requests"], r["updated"], r["unchanged"], r["roundtrips"]),
            (2644992, 444807, 2200185, 370),
        )
        self.assertEqual((r["sent"], r["received"], r["late"]), (350833, 280432, 2207))
        arms = r["arms"]
        self.assertEqual(
            [arms[k]["found"] for k in ("current", "history", "guard")],
            [28878, 29033, 29033],
        )
        self.assertEqual(
            (arms["current"]["missed_close"], arms["current"]["missed_ended"]),
            (125, 127),
        )
        self.assertEqual(arms["guard"]["wakes"], 23618)
        for m, lost, phase in study.CLOCKS:
            t = study.totals(doc, m, lost, phase)
            self.assertEqual(t["failed"] + t["updated"] + t["unchanged"], t["requests"])
            for a in t["arms"].values():
                self.assertEqual(a["missed"] + a["found"], t["episodes"])
                self.assertEqual(a["missed_close"] + a["missed_ended"], a["missed"])
        self.assertEqual(study.totals(doc, 1440)["arms"]["guard"]["push_only"], 1864)
        self.assertEqual(
            study.totals(doc, outage=True)["arms"]["history"]["found"], 28494
        )

    def test_inconsistent_aggregates_rejected(self):
        original = study.read()
        for k in (
            "updated",
            "roundtrips",
            "failed",
            "history_ended",
            "current_close",
            "guard",
        ):
            doc = deepcopy(original)
            doc["panels"]["2019"]["rows"]["60-ok-aligned"][k] = 10**8
            with self.subTest(key=k), self.assertRaises(ValueError):
                study.check(doc)

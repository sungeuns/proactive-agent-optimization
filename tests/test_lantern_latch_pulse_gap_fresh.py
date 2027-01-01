"""Shadow price freshness under contention, re-entries, delay, and a weekly close."""

import unittest
from copy import deepcopy
from random import Random

from optional import lantern_latch_pulse_gap_fresh as lab


def station(*changes):
    when = lab.base.START + 4 * lab.WEEK
    return [lab.base.ENROLL, *(when + t for t, _ in changes)], [
        100,
        *(v for _, v in changes),
    ]


def play(*stations):
    parts = {k: lab.blank() for k in ("active", "quiet")}
    lab.score_week(parts, stations, 4)
    for name, p in parts.items():
        lab.check_part(p, name == "active")
    return parts["active"] if parts["active"]["counts"]["weeks"] else parts["quiet"]


class Pilot(unittest.TestCase):
    def test_band_is_public_and_tracks_each_level_separately(self):
        trace = station((1, 83), (2, 82), (3, 80), (4, 79), (5, 78), (6, 70))
        paths, events, caps, ends, drops = lab.week_data([trace], 4)
        self.assertEqual((len(events), drops, ends), (4, 6, {(0, 3): lab.WEEK + 1}))
        [(at, raw)] = lab.publish(paths, events, 170)
        self.assertEqual((at, len(raw)), (10202, 27))
        times = [int.from_bytes(raw[i : i + 4]) for i in range(7, len(raw), 4)]
        self.assertEqual(times, [2, 3, 3, 4, 5])
        self.assertEqual(list(lab.candidates(raw, caps, at)), [(0, 3, 70)])
        single = play(trace)["modes"]["w0_d0"]
        self.assertEqual(
            (single["rows"], single["published"], single["read_bundles"]), (4, 1, 1)
        )
        for malformed in (raw[:-1], b"", raw + raw):
            with self.assertRaises(ValueError):
                list(lab.candidates(malformed, caps, at))

    def test_same_amount_after_restart_is_stale_and_changed_price_can_be_in_scope(self):
        p = play(
            station((1, 80), (2, 100), (3, 80)),
            station((1, 80), (601, 81)),
            station((50, 80), (500, 78)),
        )
        d = p["modes"]["w0_d10"]
        self.assertEqual(
            (d["candidates"], d["same"], d["restarted"], d["expired"]), (4, 2, 1, 1)
        )
        self.assertEqual((d["same_changed"], d["restarted_same"]), (1, 1))
        self.assertEqual((d["elapsed3h"], d["same3h"], d["exact3h"]), (4, 2, 1))
        self.assertEqual(d["arms"]["shadow"]["within3h"], 2)
        self.assertEqual(d["arms"]["exact"]["within3h"], 1)
        self.assertEqual(
            d["arms"]["exact"]["found"], 2
        )  # close still sees the correction
        self.assertEqual(d["read_bundles"], 3)  # simultaneous entries share a read

    def test_recheck_captures_other_current_items_and_stale_arrival_still_costs(self):
        p = play(station((1, 80), (601, 81)), station((580, 78), (610, 100)))
        d = p["modes"]["w0_d10"]
        self.assertEqual((d["expired"], d["read_bundles"]), (2, 2))
        self.assertEqual(d["arms"]["shadow"]["found"], 0)
        self.assertEqual(d["arms"]["recheck"]["found"], 1)

    def test_earlier_reentry_not_double_counted_and_deadline_is_inclusive(self):
        p = play(
            station((1, 80), (2, 81), (50, 80)),
            station((10201, 80)),
            station((10202, 80)),
        )
        row = p["modes"]["w170_d10"]
        self.assertEqual((p["counts"]["episodes"], row["sent"], row["rows"]), (4, 2, 3))
        self.assertEqual((row["same"], row["elapsed3h"]), (3, 3))
        self.assertEqual(row["arms"]["shadow"]["found"], 3)
        trial = play(station((1, 80)))["modes"]
        self.assertEqual(trial["w170_d10"]["same3h"], 1)
        self.assertEqual(trial["w170_d60"]["same3h"], 0)

    def test_publication_consumes_expired_rows_and_is_not_a_read_at_close(self):
        p = play(
            station((1, 80), (10201, 81)),
            station((lab.WEEK - 600, 75)),
            station((lab.WEEK, 80)),
        )
        d = p["modes"]["w170_d0"]
        self.assertEqual(
            (d["sent"], d["published"], d["late_bundles"], d["candidates"]),
            (2, 2, 1, 0),
        )
        self.assertEqual(d["arms"]["shadow"]["within3h"], 2)
        self.assertEqual(p["modes"]["w0_d10"]["late_bundles"], 2)
        self.assertEqual(play(station((30, 91)))["counts"]["band_changes"], 0)
        near = play(station((30, 82)))["modes"]["w0_d0"]
        self.assertEqual((near["sent"], near["candidates"]), (1, 0))

    def test_more_than_fourteen_reads_and_hourly_phase(self):
        p = play(*(station((i + 1, 80)) for i in range(30)))
        self.assertEqual(p["modes"]["w0_d0"]["read_bundles"], 30)
        self.assertEqual(p["modes"]["w170_d0"]["read_bundles"], 1)
        ticks = lab.density.CLOCKS["hourly"]
        for t in ticks:
            for at in (t - 1, t, min(t + 1, lab.WEEK)):
                self.assertEqual(lab.next_hour(at), next(i for i in ticks if i >= at))

    def test_reference_scans_prices_at_each_visit(self):
        # No timer or inequality helper from the implementation is used below.
        rng = Random(188)
        for _ in range(12):
            traces = []
            all_drops = {}
            for i in range(6):
                ticks = sorted(rng.sample(range(1, lab.WEEK + 1), 45))
                values = [100]
                for t in ticks:
                    price = rng.choice([v for v in range(76, 86) if v != values[-1]])
                    if any(
                        price <= threshold < values[-1] for threshold in range(78, 83)
                    ):
                        all_drops.setdefault(t, []).append((i, values[-1], price))
                    values.append(price)
                traces.append([(0, 100), *zip(ticks, values[1:], strict=True)])
            p = play(*(station(*v[1:]) for v in traces))
            for w in lab.WINDOWS:
                buckets = []
                for t in sorted(all_drops):
                    if not buckets or t > buckets[-1][0]:
                        buckets.append((min(t + w * 60, lab.WEEK), {}))
                    for i, a, b in all_drops[t]:
                        if a > 80 >= b:
                            buckets[-1][1][i] = t
                for d in lab.DELAYS:
                    visits = [lab.WEEK]
                    for at, signals in buckets:
                        if at + d * 60 < lab.WEEK and any(
                            next(v for t, v in reversed(traces[i]) if t <= at) <= 80
                            for i in signals
                        ):
                            visits.append(at + d * 60)
                    found = quick = 0
                    for path in traces:
                        for j, (t, v) in enumerate(path[1:], 1):
                            if path[j - 1][1] > 80 >= v:
                                end = next(
                                    (time for time, n in path[j + 1 :] if n > 80),
                                    lab.WEEK + 1,
                                )
                                visit = min(s for s in visits if s >= t)
                                if visit < end:
                                    found += 1
                                    quick += visit - t <= 10800
                    row = p["modes"][lab.key(w, d)]
                    self.assertEqual(row["read_bundles"], len(visits) - 1)
                    a = row["arms"]["recheck"]
                    self.assertEqual((a["found"], a["within3h"]), (found, quick))


class FieldEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = lab.read()

    def test_short_delay_still_has_expired_and_restarted_at_identical_price(self):
        for years, counts in (
            (lab.MAIN, (22394, 71, 3, 2, 54)),
            (lab.EXTRA, (2703, 16, 1, 1, 1)),
        ):
            for size in lab.SIZES:
                t = lab.totals(self.doc, size, 0, 10, years)
                self.assertEqual(
                    tuple(
                        t[k]
                        for k in (
                            "candidates",
                            "expired",
                            "restarted",
                            "restarted_same",
                            "same_changed",
                        )
                    ),
                    counts,
                )
                self.assertEqual(t["same"] + t["stale"], t["elapsed3h"])
                self.assertEqual(t["same3h"] - t["exact3h"], t["same_changed"])

    def test_band_active_is_a_week_subset_with_unchanged_outcome_denominators(self):
        for years, size, whole, active, matched, issues in (
            (lab.MAIN, 100, (26155, 510380), (25202, 349323), 22313, (6, 10)),
            (lab.MAIN, 500, (12172, 108160), (12110, 97682), 22322, (4, 7)),
            (lab.EXTRA, 100, (4079, 81120), (3927, 55432), 2665, (0, 4)),
            (lab.EXTRA, 500, (1992, 16900), (1980, 14872), 2667, (0, 2)),
        ):
            for only, expected in ((False, whole), (True, active)):
                t = lab.totals(self.doc, size, 170, 10, years, only)
                a = t["arms"]["recheck"]
                self.assertEqual((a["actions"], t["hourly_requests"]), expected)
                self.assertEqual(a["both_within3h"], matched)
                self.assertEqual((t["stale"], t["same_changed"]), issues)
                self.assertEqual(a["paired_target"], size == 100)
                self.assertEqual(t["active_weeks"] == t["weeks"], only)
                self.assertEqual(t["bytes"], 27 * t["rows"])

    def test_independent_hours_and_null_delay_all_arms_and_delays(self):
        prior = lab.density.read()
        for year in lab.YEARS:
            for size in lab.SIZES:
                ref = lab.density.totals(prior, size, selected=(year,))
                for w in lab.WINDOWS:
                    for d in lab.DELAYS:
                        t = lab.totals(self.doc, size, w, d, (year,))
                        self.assertEqual(
                            t["hourly_within3h"], ref["arms"]["hourly"]["within3h"]
                        )
                        self.assertEqual(t["episodes"], ref["episodes"])
                        self.assertEqual(
                            t["arms"]["recheck"]["requests"],
                            t["weeks"] + t["read_bundles"],
                        )
                        if d == 0:
                            self.assertEqual(t["stale"] + t["same_changed"], 0)
                        if w + d == 0:
                            self.assertEqual(
                                t["arms"]["exact"]["within3h"], t["episodes"]
                            )
                        for a in t["arms"].values():
                            self.assertEqual(
                                a["within3h"] + a["late"] + a["missed"], t["episodes"]
                            )

    def test_invalid_selectors_and_corrupt_evidence(self):
        for kwargs in (
            {"selected": ("2019", "2019")},
            {"selected": ()},
            {"active": 1},
            {"window": 5},
            {"size": 1},
            {"delay": 120},
        ):
            with self.assertRaises(ValueError):
                lab.totals(self.doc, **kwargs)
        for keys in (
            ("counts", "episodes"),
            ("counts", "hourly_within3h"),
            ("modes", "w170_d10", "same"),
            ("modes", "w0_d10", "late_bundles"),
            ("modes", "w170_d0", "expired"),
        ):
            altered = deepcopy(self.doc)
            node = altered["panels"]["2020"]["100"]["active"]
            for key in keys[:-1]:
                node = node[key]
            node[keys[-1]] += 100000
            with self.assertRaises(ValueError):
                lab.check(altered)

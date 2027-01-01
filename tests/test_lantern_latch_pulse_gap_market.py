"""Synthetic, offline checks. No raw Marketplace archive needed."""

import shutil
import subprocess
import unittest
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_market as market
from optional import lantern_latch_pulse_gap_packet as packet


class Market(unittest.TestCase):
    def test_exact_dollar_frame_equivalence_and_zero_second(self):
        # Non-crossing drops on another listing can start the public timer.
        # Include subsequent drops exactly on its deadline, without extending it.
        edits = [
            (1, 0, 120, 110),
            (100, 1, 120, 90),
            (3601, 0, 110, 99),
            (3602, 0, 99, 90),
            (market.WEEK - 1, 1, 103, 101),
        ]
        raw = [
            i.to_bytes(2) + t.to_bytes(4) + a.to_bytes(5) + b.to_bytes(5)
            for t, i, a, b in edits
        ]
        for window in market.WINDOWS:
            frames = list(market.publish(edits, window))
            self.assertEqual(frames, list(packet.pack(raw, window)))
            self.assertEqual(
                list(market.unpack(frames, [100, 100])),
                [(t, q) for t, _, q in packet.read_bundles(raw, window, [100, 100])],
            )
        replies = list(market.unpack(market.publish(edits, 60), [100, 100]))
        self.assertEqual(replies, [(3601, True), (7202, False), (market.WEEK, False)])
        self.assertEqual(market.schedule(replies, 10), (4201, market.WEEK))
        self.assertEqual(
            list(market.unpack(market.publish([(0, 0, 120, 100)], 0), [100])),
            [(0, True)],
        )

    def test_stale_arrivals_exhaust_slots_and_close_is_always_included(self):
        arrivals = [(k, True) for k in range(1, 20)]
        self.assertEqual(market.schedule(arrivals, 0), (*range(1, 15), market.WEEK))
        self.assertEqual(
            market.schedule([(market.WEEK - 600, True)], 10), (market.WEEK,)
        )
        self.assertEqual(
            market.hits([(0, 15, 15, 16)], market.schedule(arrivals, 0)),
            (0, set(), set()),
        )

    def test_timing_overlap_is_by_episode_and_interval_not_total(self):
        spans = [
            (0, 1, 1, 2),
            (0, 1800, 1800, 1801),
            (0, 1800, 1800, 1801),
            (0, 1810, 9000, 13000),
            (0, 1811, 10800, 13000),
        ]
        self.assertEqual(market.hits(spans, (10800, market.WEEK)), (2, {3, 4}, {4}))
        self.assertEqual(market.hits(spans, (10801, market.WEEK)), (2, {3, 4}, set()))
        self.assertEqual(market.hits(spans, (1800, market.WEEK)), (2, {1, 2}, {1, 2}))
        # The hourly check sees only the second entry. A delayed first
        # crossing packet instead sees only the first. Intersection must be 0.
        sample = market.blank()
        one = (
            166,
            [(0, 1, 1000, 1001), (1200, 1700, 1800, 1801)],
            2,
            0,
            0,
            100,
            [(1, 101, 100), (1700, 101, 100)],
        )
        market.batch(sample, [one])
        hourly, delayed = (sample["arms"][k] for k in ("hours_1", "w0_d10"))
        self.assertEqual(hourly["within3h"], 1)
        self.assertEqual(delayed["within3h"], 1)
        self.assertEqual(delayed["both_within3h"], 0)
        self.assertEqual(delayed["both_bracketed3h"], 0)

    @unittest.skipUnless(shutil.which("g++"), "optional C++ replay")
    def test_same_enrollment_both_layouts_conflict_gap_and_fee_only(self):
        def series(first, n, width):
            lines = []

            def add(hour, fee, variant="no"):
                stamp = (first * 24 - 1 + hour) * 3600 + 72
                fields = [
                    "item",
                    str(stamp),
                    "seller",
                    "9",
                    "-",
                    "-",
                    "-",
                    str(fee),
                    "-",
                    "-",
                    "-",
                    "-",
                    "yes",
                    variant,
                ]
                lines.append("\t".join(fields + ["-"] * (width - 14)) + "\n")

            for hour in range(n + 1):
                add(hour, 1)
            add(n + 1, 0.75)  # price drop, no crossing
            add(n + 2, 0)  # crossing
            add(n + 3, 1)
            add(n + 3, 0)  # conflict closes the preceding interval
            add(n + 4, 0)  # after a gap, not an observable crossing
            add(n + 5, 1, "yes")  # changed Prime status
            add(n + 6, 1)
            add(n + 7, 0)
            return "".join(lines)

        with TemporaryDirectory() as folder:
            binary = market.compile_reducer(folder)
            raw = series(16377, 672, 14) + series(16659, 336, 16)
            lines = subprocess.check_output([binary], input=raw, text=True)
        for n, part in zip((672, 336), lines.split("NEXT\n"), strict=True):
            meta, groups = market.parse(part)
            self.assertEqual(meta["train_pairs"], n)
            self.assertEqual(meta["registered"], 1)
            result = market.blank()
            market.batch(result, groups[0])
            c = result["counts"]
            self.assertEqual((c["frames"], c["episodes"], c["test_pairs"]), (3, 2, 3))
            self.assertEqual((c["after_gap"], c["censored"], c["missing"]), (1, 2, 163))
            self.assertEqual(result["arms"]["w0_d0"]["found"], 2)
            self.assertEqual(result["arms"]["w60_d0"]["found"], 1)

    def test_no_observed_pairs_still_charged(self):
        panel = market.blank()
        market.batch(panel, [(168, [], 0, 0, 0, 100, [])])
        self.assertEqual(panel["counts"]["no_pairs"], 1)
        self.assertEqual(panel["counts"]["silent"], 1)
        for key, cost in (
            ("hours_1", 169),
            ("hours_3", 57),
            ("w0_d0", 1),
            ("w60_d60", 1),
        ):
            self.assertEqual(panel["arms"][key]["requests"], cost)

    def test_years_sizes_and_paired_caps_are_verified(self):
        doc = market.read()
        first = market.totals(doc)
        self.assertEqual(
            (first["registered"], first["catalogs"], first["episodes"]),
            (9282, 4143, 350),
        )
        for year in market.YEARS:
            row = market.totals(doc, year)
            for k, arm in row["arms"].items():
                self.assertEqual(
                    arm["within3h"] + arm["late"] + arm["missed"], row["episodes"]
                )
                self.assertEqual(
                    arm["operations"],
                    sum(
                        market.totals(doc, year, size)["arms"][k]["operations"]
                        for size in market.SIZES
                    ),
                )
        doc["panels"]["2015"]["parts"]["one"]["arms"]["w60_d0"]["both_bracketed3h"] += (
            10**8
        )
        with self.assertRaises(ValueError):
            market.check(doc)

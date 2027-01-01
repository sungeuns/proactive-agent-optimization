"""Independent schedule, product, packet and holdout checks. No network or archive needed."""

import itertools
import json
import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path

from optional import catch_renew_calendar as first
from optional import catch_renew_spacing as second
from tools import offerwatch_renew_calendar as model

START = 1767225600000
END, REVIEW = START + 2 * model.DAY, START + 10 * model.DAY
EXAMPLES = first.ROOT / "examples/renew-calendar"
BRIEF = (EXAMPLES / "brief.csv").read_bytes()
SHIFT = (EXAMPLES / "shift.csv").read_bytes()


def encode(rows):
    return (
        "\n".join([model.HEADER, *[",".join(map(str, r)) for r in rows]]) + "\n"
    ).encode()


def run(args, data=b""):
    p = subprocess.run(
        [sys.executable, "-B", str(Path(model.__file__)), *map(str, args)],
        input=data,
        capture_output=True,
        check=False,
    )
    return p.returncode, p.stdout


class LocalPriceTool(unittest.TestCase):
    def test_both_demos(self):
        for blob, chosen, wrong in [
            (BRIEF, ["BOX", "CUP", "PEN"], 0),
            (SHIFT, ["BAG", "BOX", "PEN"], 1),
        ]:
            score = model.compare(blob, END, REVIEW)
            self.assertEqual(
                (score["enrolled"], score["scans"], score["eligible"]), (4, 8, 3)
            )
            self.assertEqual(score["methods"]["two"]["outside"], wrong)
            self.assertEqual(score["methods"]["two"]["total_reads"], 16)
            self.assertEqual(score["methods"]["all"]["total_reads"], 32)
            packed = model.pack(blob)
            self.assertEqual(model.inspect(packed, START, REVIEW)["check"], chosen)
            self.assertEqual(
                model.inspect(packed, START + 8 * model.DAY, REVIEW)["check"], ["BOX"]
            )
            self.assertEqual(
                model.inspect(packed, START + 9 * model.DAY, REVIEW)["check"], []
            )
            self.assertNotIn(str(START).encode(), packed)
            self.assertNotIn(b"\n", packed)

    def test_pipe_roundtrip(self):
        status, packet = run(["--pack"], SHIFT)
        self.assertEqual((status, packet), (0, model.pack(SHIFT)))
        rc, data = run(["--since-ms", START, "--review-ms", REVIEW], packet)
        self.assertEqual((rc, json.loads(data)["check"]), (0, ["BAG", "BOX", "PEN"]))
        for option in (["--spacing"], ["--end-ms", END]):
            rc, data = run([*option, "--review-ms", REVIEW], BRIEF)
            self.assertEqual((rc, json.loads(data)["eligible"]), (0, 3))
            rc, data = run(
                [*option, "--review-ms", REVIEW, "--schedule-from-ms", START]
            )
            result = json.loads(data)
            self.assertEqual((rc, result["status"]), (0, "targets"))
            self.assertIn(
                [START + 288000000, START + 576000000], result["earliest_ms"].values()
            )

    def test_hold_does_not_echo_input(self):
        for argv in (
            ["--pack"],
            ["--pack", "--review-ms", REVIEW],
            ["--end-ms", END],
            ["--spacing", "--review-ms", REVIEW],
            ["--since-ms", START, "--review-ms", REVIEW],
        ):
            self.assertEqual(run(argv, b"private SKU"), (2, b'{"status":"hold"}\n'))

    def test_duplicate_missing_conflicting_or_unbounded(self):
        x = ["A", 1, 2, 10, 7]
        y = ["A", 3, 4, 10, 5]
        for rows in (
            [x],
            [x, x, y],
            [x, ["B", 1, 2, 10, 5], y],
            [x, y, ["B", 3, 4, 10, 5]],
            [x, ["A", 2, 3, 10, 5]],
            [x, ["A", 5, 4, 10, 5]],
            [x, ["A", 3, 4, 9, 10]],
            [x, ["A", 3, 4, 9, 0]],
            [x, ["A", 3, 4, 9, "01"]],
            [y, x],
            [["=C", 1, 2, 10, 7], y],
            [[str(s), t, t, 10, 5] for t in (1, 2) for s in range(101)],
            [["a", t, t, 10, 5] for t in range(1, 5002)],
        ):
            with self.assertRaises(ValueError):
                model.pack(encode(rows))
        for blob in (
            b"\xff",
            BRIEF + b"\n",
            BRIEF + b" " * model.LIMIT,
            BRIEF.replace(b"unit", b"unit,extra"),
        ):
            with self.assertRaises(ValueError):
                model.pack(blob)
        self.assertEqual(
            model.pack(b"\xef\xbb\xbf" + BRIEF.replace(b"\n", b"\r\n")),
            model.pack(BRIEF),
        )

    def test_malformed_packet_rejected_as_a_whole(self):
        row = ["A", 10, 5, 2, 3, 10]
        for bad in (
            [],
            {},
            [True, 9, [row]],
            [9, 8, [row]],
            [8, 9, []],
            [8, 9, [row, row]],
            [8, 9, [row, ["Z", 10, 12]]],
            [8, 9, [row, ["9", 5, 3]]],
            [8, 9, [["A", 10, True]]],
            [8, 9, [["A", 10, 10, 1, 2, 10]]],
            [8, 9, [["A", 10, 8, 1, 8, 10]]],
            [8, 9, [["a b", 1, 1]]],
            [8, 9, [["B", 10, 4, 2, 2, 0]]],
        ):
            with self.assertRaises(ValueError):
                model.inspect(json.dumps(bad).encode(), 1, 7)
        for since, review in [(START, REVIEW + 1), (REVIEW, REVIEW), (0, REVIEW)]:
            with self.assertRaises(ValueError):
                model.inspect(model.pack(BRIEF), since, review)

    def test_exhaustive_latest_price_and_private_cutoffs(self):
        # No look-ahead. Vary normal amounts, repeated discounts and the registration boundary.
        choices = [(8, 8), (10, 10), (14, 14), (12, 7)]
        for middle in itertools.product(choices, repeat=4):
            for final in (7, 8, 10, 12):
                prices = [(12, 7), *middle, (12, final)]
                raw = encode(
                    [["A", i * 10, i * 10 + 4, *p] for i, p in enumerate(prices, 1)]
                )
                packet = model.pack(raw)
                for cutoff in (10, 19, 20, 21, 30, 50):
                    normals = [
                        u
                        for i, (r, u) in enumerate(middle, 2)
                        if u == r and i * 10 > cutoff
                    ]
                    expected = bool(normals and final < 12 and final < normals[-1])
                    self.assertEqual(
                        bool(model.inspect(packet, cutoff, 60)["check"]), expected
                    )

    def test_early_stop_can_be_wrong_in_either_direction(self):
        times = [(n, n) for n in (10, 20, 30, 40)]
        slots = model.spacing(times, 40)
        rows = model.evaluate([[95, -120, -90, 100], [95, -90, -120, 100]], slots)
        self.assertEqual(rows["eligible"], 1)
        stop = rows["methods"]["stop_even_2"]
        self.assertEqual((stop["hit"], stop["outside"], stop["missed"]), (0, 1, 1))
        self.assertEqual(rows["methods"]["even_2"]["hit"], 1)

    def test_round_to_market_and_include_incomplete(self):
        slots = model.spacing([(n, n) for n in (10, 20, 30, 40)], 40)
        rows = model.evaluate([[9, -10, -10, 9]] * 100 + [[9, 0, -10, 9]], slots)
        self.assertEqual(
            (rows["enrolled"], rows["complete"], rows["eligible"]), (101, 100, 100)
        )
        a, b = [rows["methods"][k] for k in ("stop_even_2", "even_2")]
        self.assertEqual((a["reads"], a["batches"], a["total_batches"]), (102, 3, 7))
        self.assertEqual((b["reads"], b["batches"], b["total_batches"]), (202, 4, 8))

    def test_no_backfill_and_no_duplicate_probes(self):
        self.assertEqual(model.schedule([(1, 1), (2, 2), (10, 10)], 4, 10)["two"], [])
        self.assertEqual(
            model.schedule([(1, 1), (8, 8), (10, 10)], 4, 10)["thirds"], [1]
        )
        self.assertEqual(model.spacing([(1, 1), (2, 2)], 2)["even_2"], [])
        self.assertEqual(model.evenly_spaced(1, 11, 2), [5, 8])
        for times in (
            [(1, 1), (9, 10), (11, 11)],
            [(1, 1), (7, 7), (9, 9)],
            [(1, 4), (10, 10)],
        ):
            with self.assertRaises(ValueError):
                model.schedule(times, 4, 10)

    def test_regular_at_registration_distinct_from_notification_rule(self):
        raw = encode([["a", 1, 2, 10, 10], ["a", 5, 6, 10, 7]])
        self.assertEqual(model.compare(raw, 3, 5)["enrolled"], 0)
        # A watch older than the first price observation can still qualify.
        self.assertEqual(model.inspect(model.pack(raw), 2, 5)["check"], [])


class PriceHoldouts(unittest.TestCase):
    def test_distinct_dates_and_products_per_market(self):
        seen = set()
        for meta in (
            first.metadata(),
            second.metadata(),
            json.loads(first.source.MANIFEST.read_bytes())["files"],
        ):
            days = {r["start"][:10] for r in meta}
            self.assertFalse(seen.intersection(days))
            seen.update(days)
            self.assertTrue(
                all(a["end"] < b["start"] for a, b in itertools.pairwise(meta))
            )

    def test_two_clocks_per_panel(self):
        for lab in first, second:
            meta = lab.metadata()
            offsets = list(lab.windows(meta))
            self.assertEqual(len(offsets), 15)
            for (i, j), (lo, hi, slots) in zip(first.PAIRS, offsets, strict=True):
                if lab is first:
                    a, b = map(first.at, (first.STARTS[i], first.STARTS[j]))
                    first_read = first.at(first.CLOSES[i]) + model.DAY
                    rule, thirds = "two", "thirds"
                else:
                    a, b = second.MONDAYS[i], second.MONDAYS[j]
                    first_read = a + model.DAY
                    rule, thirds = "edges", "even_2"
                stamps = [
                    int(
                        datetime.fromisoformat(
                            f["start"].replace("Z", "+00:00")
                        ).timestamp()
                    )
                    * 1000
                    for f in meta[lo : hi + 1]
                ]
                for name, goals in (
                    (rule, [first_read, b - model.DAY]),
                    (thirds, [(2 * a + b) / 3, (a + 2 * b) / 3]),
                ):
                    pts = {
                        next(k for k, t in enumerate(stamps) if t >= goal)
                        for goal in goals
                    }
                    self.assertEqual(slots[name], sorted(pts - {len(stamps) - 1}))

    def test_calendar_independent_replay(self):
        report = first.verify()
        t = report["total"]
        self.assertEqual(
            (t["enrolled"], t["complete"], t["active"], t["eligible"], t["same"]),
            (127242, 127070, 20314, 15552, 10868),
        )
        self.assertEqual(
            [r["methods"]["two"]["hit"] for r in report["pairs"]],
            [0, 0, 476, 517, 96, 24, 84, 3853, 563, 40, 226, 2119, 64, 748, 166],
        )
        self.assertEqual(
            [r["methods"]["thirds"]["hit"] for r in report["pairs"]],
            [0, 8, 520, 3140, 559, 0, 84, 4624, 904, 40, 266, 3646, 72, 1076, 166],
        )
        self.assertEqual(t["methods"]["stop"]["reads"], 191533)
        self.assertEqual(report["adjacent"]["eligible"], 454)
        self.assertFalse(any(report["passed"].values()))

    def test_later_disjoint_replay(self):
        report = second.verify()
        t = report["total"]
        self.assertEqual(
            (t["enrolled"], t["complete"], t["active"], t["eligible"], t["same"]),
            (551339, 550976, 63662, 4368, 1482),
        )
        self.assertEqual(
            [r["methods"]["even_2"]["hit"] for r in report["pairs"]],
            [0, 38, 218, 285, 2038, 168, 361, 328, 155, 32, 40, 56, 0, 8, 0],
        )
        self.assertEqual(
            [t["methods"][f"even_{n}"]["hit"] for n in model.COUNTS],
            [3529, 3727, 4078, 4199, 4254],
        )
        self.assertEqual(t["methods"]["stop_even_2"]["batches"], 9062)
        self.assertFalse(any(report["passed"].values()))

    def test_reject_wrong_interval_and_impossible_counts(self):
        for lab in first, second:
            record = json.loads(lab.FILE.read_bytes())
            record["pairs"][1]["first"] += 1
            with self.assertRaises(ValueError):
                lab.report(record)
            record = json.loads(lab.FILE.read_bytes())
            record["regions"]["us"][0]["methods"]["current"]["outside"] += 1
            with self.assertRaises(ValueError):
                lab.report(record)

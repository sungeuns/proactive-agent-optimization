"""Independent strict target oracle, small archived traces and raw C++ integration."""

import collections
import copy
import itertools
import json
import shutil
import subprocess
import tempfile
import unittest

from optional import catch_renew_firstagain_history as study
from optional import catch_renew_firstagain_history_source as source


def oracle(values, pct):
    """Use chronological tuples, de-duplicate with groupby and calculate a suffix independently."""
    horizon = len(values) - 1
    budget = sum(values[0]) * (100 + pct) // 100
    starts = [i for i in range(horizon // 2 + 1) if sum(values[i]) <= budget]
    if not starts:
        return None
    anchor = starts[0]
    past = values[anchor:-1]
    last = values[-1]
    gap = len(past)
    previous = [i for i, r in enumerate(past) if sum(r) > budget]
    if sum(last) > budget:
        came_back = bool(previous) and any(
            sum(r) <= budget for r in past[previous[0] :]
        )
        return (gap, 3 if came_back else 2, 0, 0, 0, 0, 0, 0, 0)
    suffix = values[anchor + 1 :]
    changes = [k for k, _ in itertools.groupby(suffix)]
    peaks = [
        r for i, r in enumerate(suffix) if all(sum(r) > sum(z) for z in suffix[i + 1 :])
    ]

    def count(rows):
        return next((i for i, r in enumerate(reversed(rows), 1) if sum(r) > budget), 0)

    high_price = max(r[0] for r in past)
    max_fee = max(r[1] for r in past)
    indexes = int(high_price + last[1] > budget) + 2 * int(
        high_price + max_fee > budget
    )
    shipping = int(bool(previous) and past[previous[-1]][0] == suffix[previous[-1]][0])
    return (
        gap,
        int(bool(previous)),
        count(suffix),
        count(changes),
        count(peaks),
        len(changes),
        len(peaks),
        indexes,
        shipping,
    )


def tsv(sku, ts, price, fee, flag="yes", seller="one"):
    fields = [sku, ts, seller, price, "", "", "", fee, "", "", "", "", flag, "no"]
    return "\t".join(map(str, fields)) + "\n"


class FirstAgainHistory(unittest.TestCase):
    def test_published_tables(self):
        report = study.check()["panels"]
        online = json.loads(study.ONLINE.read_bytes())["files"]
        doc = (study.ROOT / "research/catch-renew-firstagain-history.ko.md").read_text()
        lines = [s for s in doc.splitlines() if s.startswith("| 20")]
        expected = []
        for group in range(3):
            for h, period in [("24", "시간별"), ("14", "일별")]:
                for key, year in [("1", 2014), ("2", 2015)]:
                    entry = report[key][h]
                    r = entry["-5"]
                    methods = r["methods"]
                    records = online[key][h]["-5"]
                    if group == 0:
                        row = [
                            entry["sizes"]["complete"],
                            r["windows"],
                            r["inside"],
                            r["continuous"],
                            r["live"],
                            r["closed"],
                        ]
                    elif group == 1:
                        row = [
                            methods[k][n]["right"]
                            for k in study.KINDS
                            for n in (
                                ["1", "2", "4", "8"] if k == "snapshot" else ["2", "8"]
                            )
                        ]
                        row.append(r["live"])
                    else:
                        row = [
                            r["live"],
                            records["A"]["liveEvicted"],
                            *(records[m]["found"] for m in "ABC"),
                        ]
                    expected.append(
                        f"| {year} {period} | "
                        + " | ".join(f"{n:,}" for n in row)
                        + " |"
                    )
        self.assertEqual(lines, expected)

    @unittest.skipUnless(shutil.which("g++"), "source audit needs g++")
    def test_older_high_and_cursor(self):
        start = 16328 * 86400 + 23 * 3600
        # A has just evicted 101 when a single new high can clear the remaining stack.
        values = [100, 101, 100, 99, 98, 97, 96, 95, 94, 93] + [100] * 15
        rows = [tsv("a", start + 3600 * i, p, 0) for i, p in enumerate(values)]
        # A stale high from before the very first notification is never admissible.
        rows += [
            tsv("b", start + 3600 * i, 100 if i == 0 else 95, 0) for i in range(25)
        ]
        with tempfile.TemporaryDirectory() as folder:
            command = source.compile_reducer(folder)
            raw = subprocess.run(
                [command, "1"],
                input="".join(rows),
                text=True,
                capture_output=True,
                check=True,
            )
        panel = source.parse(raw.stdout)["online"]["24"]
        self.assertEqual(panel["0"]["A"]["found"], 0)
        self.assertEqual(panel["0"]["B"]["found"], 1)
        self.assertEqual(panel["0"]["C"]["found"], 1)
        for m in "ABC":
            self.assertEqual(panel["-5"][m]["falseIfNoCursor"], 1)
            self.assertEqual(panel["-5"][m]["found"], 0)

    def test_recompute(self):
        report = study.check()
        self.assertEqual(set(report["panels"]), {"1", "2"})
        self.assertEqual(len(report["panels"]["1"]["24"]), 6)

    def test_mixed_prices_and_shipping(self):
        self.assertEqual(oracle([(100, 0), (95, 5), (100, 0)], 0)[7], 2)
        self.assertEqual(oracle([(100, 0), (100, 1), (100, 0)], 0)[-1], 1)
        self.assertEqual(oracle([(100, 0), (99, 0), (91, 9)], 0)[7], 1)
        self.assertEqual(oracle([(100, 0), (101, 0), (100, 0)], 1)[1], 0)
        self.assertEqual(oracle([(100, 0), (101, 0), (100, 0)], 0)[1], 1)
        self.assertEqual(oracle([(100, 0), (105, 0), (96, 0)], -5), None)
        self.assertEqual(
            oracle([(100, 0), (95, 0), (96, 0), (95, 0), (96, 0)], -5)[1], 3
        )

    def test_truncation(self):
        x = [(100, 0), (101, 0)] + [(97, 0)] * 23
        self.assertEqual(oracle(x, 0)[:7], (24, 1, 24, 2, 2, 2, 2))
        y = [(100, 0), (101, 0)] + [(97, i % 2) for i in range(23)]
        self.assertEqual(oracle(y, 0)[:7], (24, 1, 24, 24, 3, 24, 3))

    def test_reject_tampering(self):
        fixture = json.loads(study.RAW.read_bytes())

        def check(change):
            data = copy.deepcopy(fixture)
            change(data["files"]["1"])
            with self.assertRaises(ValueError):
                study.summarize(data)

        check(lambda f: f["sizes"]["24"].update(complete=1))
        check(lambda f: f["tables"]["14"].pop("5"))
        check(lambda f: f["tables"]["24"]["-5"][0].__setitem__(1, 8))
        check(lambda f: f["tables"]["24"]["0"].reverse())

    @unittest.skipUnless(shutil.which("g++"), "source audit needs g++")
    def test_full_hour_parser(self):
        rows = []
        sec = 16328 * 86400 + 23 * 3600
        ts_first = 16328 * 86400
        options = ((100, 0), (99, 1), (95, 0), (100, 1))
        baseline = {k: collections.Counter() for k in study.OFFSETS}
        for i, seq in enumerate(itertools.product(options, repeat=5)):
            track = (
                [(100, 0), seq[0]]
                + [seq[1]] * 8
                + [seq[2]] * 5
                + [seq[3]] * 9
                + [seq[4]]
            )
            self.assertEqual(len(track), 25)
            for pct in study.OFFSETS:
                row = oracle(track, pct)
                if row:
                    baseline[pct][row] += 1
            for j, (price, fee) in enumerate(track):
                rows.append(tsv("hour" + str(i), sec + 3600 * j, price, fee))
        # The anchor and terminal times on arbitrary synthetic tracks are still chronological.
        for sid in ("missing", "invalid", "prime", "duplicate", "conflict"):
            for j in range(25):
                t = sec + j * 3600
                if j == 10 and sid == "missing":
                    continue
                rows.append(
                    tsv(
                        sid,
                        t,
                        100,
                        -1 if j == 1 and sid == "invalid" else 0,
                        "no" if j == 1 and sid == "prime" else "yes",
                    )
                )
                if j == 10 and sid in ("conflict", "duplicate"):
                    rows.append(tsv(sid, t, 101 if sid == "conflict" else 100, 0))
                    rows.append(tsv(sid, t + 1, 101, 0))
        for day in range(15):
            rows.append(
                tsv(
                    "daily",
                    ts_first + 86400 * day,
                    95 if day > 0 else 100,
                    6 if day == 4 else 0,
                )
            )
        with tempfile.TemporaryDirectory() as folder:
            command = source.compile_reducer(folder)
            raw = subprocess.run(
                [command, "1"],
                input="".join(rows),
                text=True,
                capture_output=True,
                check=True,
            )
        parsed = source.parse(raw.stdout)
        self.assertEqual(parsed["sizes"]["24"]["complete"], 1025)
        self.assertEqual(parsed["sizes"]["24"]["changed"], 1)
        self.assertEqual(parsed["sizes"]["24"]["invalid"], 2)
        self.assertEqual(parsed["sizes"]["24"]["missing"], 1)
        self.assertEqual(parsed["sizes"]["14"]["complete"], 1)
        self.assertEqual(parsed["tables"]["14"]["-5"][0][1:5], [1, 11, 2, 2])
        for pct, expected in baseline.items():
            unchanged = oracle([(100, 0)] * 25, pct)
            if unchanged:
                expected[unchanged] += 1
            actual = parsed["tables"]["24"][str(pct)]
            self.assertEqual(
                [list(r) + [n] for r, n in sorted(expected.items())], actual
            )
            study.tally(actual, 24, pct)

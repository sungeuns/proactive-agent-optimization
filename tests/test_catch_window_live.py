"""Offline audit of the observed Woo jobs, two calls per lane and exact-price frames."""

import base64
import copy
import itertools
import json
import unittest
import zlib
from collections import Counter

from optional import catch_window_live as live

LANES = ("regular", "biggest", "html", "json")
SKUS = tuple(f"WX-{n}" for n in range(1, 7))
RANGES = ((0, 2), (2, 3), (2, 3), (3, 5), (3, 5), (5, 7))


def frames(wave):
    return json.loads(zlib.decompress(base64.b64decode(wave["frames"], validate=True)))


def times(segment):
    stamp, kind, offsets = segment
    ends = list(itertools.accumulate(offsets, initial=stamp))
    return [(a, kind, b) for a, b in zip(ends[::2], ends[1::2], strict=True)]


class WindowLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(live.FILE.read_bytes())
        cls.result = live.verify(cls.doc)

    def test_calendar_independent_two_visit_oracle(self):
        d = self.doc

        def caught(a, b):
            return {
                sku: a if lo <= a <= hi else b
                for sku, (lo, hi) in zip(SKUS, RANGES, strict=True)
                if lo <= a <= hi or lo <= b <= hi
            }

        pairs = {p: caught(*p) for p in itertools.combinations(range(8), 2)}
        self.assertEqual([p for p, c in pairs.items() if len(c) == 6], [(2, 5)])
        self.assertEqual(
            self.result["regular_phases"], [len(pairs[i, i + 4]) for i in range(4)]
        )
        self.assertEqual(self.result["regular_phases"], [3, 4, 4, 5])
        self.assertEqual(
            d["methods"],
            {"regular": [2, 6], "biggest": [0, 3], "html": [2, 5], "json": [2, 5]},
        )
        self.assertEqual(
            self.result["positions"],
            {k: pairs[tuple(v)] for k, v in d["methods"].items()},
        )
        self.assertEqual(
            [len(self.result["positions"][k]) for k in LANES], [4, 5, 6, 6]
        )

    def audit_jobs(self, d):
        self.assertEqual(d["before"], d["after"])
        self.assertEqual(d["before"], {"orders": 0, "sessions": 1})
        self.assertEqual(d["versions"]["timezone"], "Asia/Seoul")
        self.assertEqual(d["versions"]["woocommerce"], "11.4.1")
        self.assertIs(type(d["registered"]), int)
        self.assertGreater(d["registered"], 0)
        self.assertLess(d["registered"], min(p["start_ms"] for p in d["windows"]))
        expected = {}
        for sku, (lo, hi) in zip(SKUS, RANGES, strict=True):
            expected[sku, "start"] = lo
            expected[sku, "end"] = hi + 1
        bucket = [wave["jobs"] for wave in d["observations"]] + [d["end_jobs"]]
        previous = d["registered"]
        for i, jobs in enumerate(bucket):
            for job in jobs:
                self.assertEqual(expected.pop((job["sku"], job["edge"])), i)
                self.assertGreaterEqual(job["at"], previous)
                self.assertGreaterEqual(job["at"], job["due_ms"])
                self.assertLess(job["at"], d["base"] + 8000 * i)
                previous = job["at"]
        self.assertFalse(expected)

    def test_jobs_in_correct_waves(self):
        self.audit_jobs(self.doc)
        d = copy.deepcopy(self.doc)
        d["observations"][1]["jobs"] = d["observations"][0]["jobs"]
        d["observations"][0]["jobs"] = []
        with self.assertRaises(AssertionError):
            self.audit_jobs(d)

    def test_budget_and_fee_inclusive_bills(self):
        queries = Counter()
        seen = {lane: set() for lane in LANES}
        for wave in self.doc["observations"]:
            queries.update(wave["reads"].keys())
            for lane, (_, stop, rows) in wave["reads"].items():
                self.assertEqual([r["sku"] for r in rows], list(SKUS))
                candidates = {
                    x["sku"]
                    for x in rows
                    if x["on_sale"] and x["unit"] + 4000 <= 100000
                }
                bills = wave["carts"][lane]
                self.assertEqual(set(bills), candidates - seen[lane])
                seen[lane].update(bills)
                for sku, bill in bills.items():
                    self.assertGreaterEqual(bill["start"], stop)
                    self.assertEqual(bill["total"], bill["unit"] + 4000)
                    self.assertEqual(bill["total"], 100000 - 1000 * int(sku[-1]))
        self.assertEqual(queries, Counter(dict.fromkeys(LANES, 2)))
        self.assertEqual(sum(map(len, seen.values())), 21)
        self.assertEqual(seen["html"], seen["json"])
        self.assertEqual(seen["html"], set(SKUS))

    def test_rebuild_frames_without_grader(self):
        durations, latencies, gaps = [], [], []
        count = 0
        for i, wave in enumerate(self.doc["observations"]):
            if not wave["reads"]:
                self.assertNotIn("frames", wave)
                continue
            t = self.doc["base"] + i * 8000
            for sku, lanes in frames(wave).items():
                for lane, sample in lanes.items():
                    count += 1
                    trace = sample["trace"]
                    pixels = [f for seg in trace for f in times(seg)]
                    self.assertLessEqual(pixels[0][2], t)
                    self.assertGreaterEqual(pixels[-1][0], t + 5050)
                    gaps.extend(b[2] - a[0] for a, b in itertools.pairwise(pixels))
                    bill = wave["carts"].get(lane, {}).get(sku)
                    if not bill:
                        self.assertEqual([s[1] for s in trace], ["blank"])
                        self.assertEqual(sample["sends"], [])
                        continue
                    self.assertEqual([s[1] for s in trace], ["blank", "exact", "blank"])
                    issued, _, _ = sample["sends"][0]
                    self.assertGreaterEqual(issued, bill["end"])
                    first = times(trace[1])[0][2]
                    last = times(trace[1])[-1][0]
                    self.assertGreaterEqual(first, issued)
                    self.assertLess(times(trace[2])[0][2], t + 5000)
                    durations.append(last - first)
                    latencies.append(first - t)
        self.assertEqual((count, len(durations)), (120, 21))
        self.assertGreaterEqual(min(durations), 3000)
        self.assertLessEqual(max(gaps), 100)
        self.assertEqual([min(durations), max(durations)], self.result["ms"])
        self.assertEqual([min(latencies), max(latencies)], self.result["first"])
        self.assertEqual(max(gaps), self.result["gap_ms"])
        self.assertEqual(self.result["unknown"], 0)

    def test_reject_record_mutations(self):
        t = self.doc["base"] + 16000
        for path, value in (
            (("sources", "clock"), "old"),
            (("after", "orders"), 1),
            (("templates", "WX-2", "wrong"), self.doc["templates"]["WX-2"]["exact"]),
            (("windows", 0, "end_ms"), t),
            (("registered",), self.doc["base"] - 2000),
            (("methods", "html"), [0, 3]),
            (("observations", 0, "jobs", 0, "at"), self.doc["base"]),
            (("observations", 1, "frames"), ""),
            (("observations", 2, "reads", "json", 1), t + 1150),
            (("observations", 2, "reads", "html", 2, 0, "on_sale"), False),
            (("observations", 2, "carts", "html", "WX-1", "start"), t),
            (("observations", 2, "carts", "html", "WX-1", "total"), 95000),
            (("observations", 2, "carts", "regular", "WX-2", "qty"), True),
            (("observations", 2, "carts", "json"), {}),
            (("observations", 2, "frames"), self.doc["observations"][5]["frames"]),
            (("end_jobs",), []),
        ):
            d = copy.deepcopy(self.doc)
            row = d
            for key in path[:-1]:
                row = row[key]
            row[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                live.verify(d)

    def test_reject_false_screen_and_notification_timing(self):
        for case in (
            "duplicate",
            "wrong",
            "short",
            "no_transfer",
            "unexpected",
            "early",
        ):
            d = copy.deepcopy(self.doc)
            wave = d["observations"][2]
            rows = frames(wave)
            panel = rows["WX-1"]["html"]
            if case == "duplicate":
                panel["sends"] *= 2
            elif case == "wrong":
                panel["trace"][1][1] = "wrong"
                panel.update(live.screen._summary(panel["trace"]))
            elif case == "short":
                # Preserve full sample coverage but shorten the actual visible segment.
                trace = panel["trace"]
                visible = times(trace[1])
                cutoff = visible[0][2] + 2900
                pixels = [frame for seg in trace for frame in times(seg)]
                adjusted = [
                    (a, "blank" if a >= cutoff else kind, b) for a, kind, b in pixels
                ]
                panel["trace"] = live.screen._runs(adjusted)
                panel.update(live.screen._summary(panel["trace"]))
                self.assertLess(panel["ms"], 3000)
                self.assertLessEqual(panel["gap"], 100)
            elif case == "no_transfer":
                panel["sends"] = []
            elif case == "unexpected":
                rows["WX-6"]["html"] = panel
            else:
                panel["sends"][0][0] = wave["carts"]["html"]["WX-1"]["end"] - 1
            wave["frames"] = base64.b64encode(
                zlib.compress(json.dumps(rows).encode())
            ).decode()
            with self.subTest(case=case), self.assertRaises(ValueError):
                live.verify(d)

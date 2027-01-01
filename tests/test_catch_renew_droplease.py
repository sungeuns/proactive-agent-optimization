"""Independent invariants for the DropLease shop and persistent subscriber."""

import io
import unittest
import zipfile
from copy import deepcopy
from statistics import median

from optional import catch_renew_droplease as screen
from optional import catch_renew_droplease_fence as fence
from optional import catch_renew_droplease_kit as kit
from optional import catch_renew_droplease_timer as timer
from tools import offerwatch_renew_droplease_timing as timing


class OfflineCase(unittest.TestCase):
    def test_totals(self):
        doc = screen.frozen()
        summary = screen.report(doc)
        normal = summary["normal"]
        self.assertEqual(normal["markup"], normal["lease"])
        self.assertEqual(normal["lease"]["correct"], 13292)
        self.assertEqual(normal["lease"]["eligible"], 33523)
        self.assertEqual(summary["bypass"]["lease"]["wrong"], 4490)
        for k in normal:
            self.assertEqual(normal[k], summary["running"][k] + summary["restart"][k])
            for group in (normal, summary["bypass"]):
                s = group[k]
                self.assertEqual(s["wrong"], s["priceError"] + s["invalid"])
                self.assertEqual(
                    s["eligible"], s["correct"] + s["priceError"] + s["hidden"]
                )

    def test_best_from_materialized_readings(self):
        cases = [
            c for r in screen.frozen()["runs"] for c in r["cases"] if not c["breach"]
        ]
        observations = []
        for c in cases:
            for row, dt, goal in screen.segments(c):
                if row["phase"] == "off":
                    continue
                observations.append(
                    (
                        -1
                        if row["phase"] == "first"
                        else row["at"] - c["quote"]["end"],
                        dt,
                        goal,
                    )
                )

        def replay(ms):
            good = bad = 0
            for age, dt, goal in observations:
                if age < ms:
                    if goal == 105000:
                        good += dt
                    else:
                        bad += dt
            return good, bad

        best = screen.best(cases)
        self.assertEqual(best, {"ttl": 347, "correct": 6169})
        self.assertEqual(replay(best["ttl"]), (6169, 0))
        self.assertGreater(replay(best["ttl"] + 1)[1], 0)
        actual = screen.score(cases)
        for duration in (250, 600, 1000):
            item = actual["t" + str(duration)]
            self.assertEqual(replay(duration), (item["correct"], item["wrong"]))

    def test_guards(self):
        doc = screen.frozen()
        for index in (0, 1):
            row = doc["runs"][0]["cases"][index]
            plan = screen.live.design(1)[index]
            for field in ("until", "closed", "resume"):
                corrupt = deepcopy(row)
                corrupt[field] = row["stop"] + 10000
                with self.assertRaises(ValueError):
                    screen.audit(corrupt, plan, index + 1)
        for mutation in ("pid", "probe", "restored", "html", "stale"):
            row = deepcopy(doc["runs"][0]["cases"][1])
            w = row["worker"]
            if mutation == "pid":
                for event in w:
                    event["pid"] = w[0]["pid"]
            elif mutation == "probe":
                w[3]["error"] = "timeout"
            elif mutation == "restored":
                row["restored"] = row["cut"]
            elif mutation == "html":
                w[2]["html"] = w[-1]["html"]
            else:
                w[4]["watch"]["offer"]["end"] += 1
            with self.assertRaises(ValueError):
                screen.audit(row, plan, 2)

    def test_balanced_cases(self):
        doc = screen.frozen()
        cases = [c for r in doc["runs"] for c in r["cases"]]
        self.assertEqual(len(cases), 40)
        for a, b in zip(cases[:20], reversed(cases[20:]), strict=True):
            self.assertNotEqual(a["restart"], b["restart"])
            for k in ("span", "scene", "breach", "swap"):
                self.assertEqual(a[k], b[k])
        self.assertEqual(
            sum(x["op"] == "failed" for c in cases for x in c["worker"]), 80
        )
        for r in doc["runs"]:
            normal = [c for c in r["cases"] if not c["breach"]]
            self.assertEqual(
                sorted(c["span"] for c in normal), sorted(c["swap"] for c in normal)
            )

    def test_isolated_writer(self):
        doc = fence.frozen()
        result = fence.report(doc)
        self.assertEqual(sum(x["faster"] for x in result.values()), 24)
        self.assertEqual(sum(x["inside"]["old"] for x in result.values()), 24)
        self.assertEqual(sum(x["direct"]["early"] for x in result.values()), 17)
        for key in ("left", "until"):
            candidate = deepcopy(doc)
            row = next(r for r in candidate["runs"][0] if r["mode"] == "inside")
            row["write"]["edit"]["guard"][key] = 0
            with self.assertRaises(ValueError):
                fence.report(candidate)

    def test_timer_uses_no_future_samples(self):
        doc = timer.frozen()
        result = timer.report(doc)
        for mode, wait, total in (
            ("inside", 3409, 9777),
            ("external", 1, 14164),
            ("adaptive", 74, 9944),
            ("lead175", 38, 10313),
        ):
            self.assertEqual(
                (result[mode]["wait"], result[mode]["duration"]), (wait, total)
            )
            self.assertEqual(result[mode]["early"], 0)
        for group in doc["runs"]:
            seen = []
            for r in group:
                seen.append(r["initial"]["guard"]["entered"] - r["reset"])
                if r["mode"] == "adaptive":
                    self.assertEqual(r["lead"], timing.estimate(seen))
        next(r for r in doc["runs"][0] if r["mode"] == "adaptive")["lead"] += 1
        with self.assertRaises(ValueError):
            timer.report(doc)

    def test_timing_limits(self):
        for seq in (
            [],
            [1],
            [1, 2, 3],
            [190, 191],
            [5000] * 4,
            [1, 50, 90, 120, 160, 200, 280],
        ):
            for term in (0, 35, 100, 210, 350, 650):
                r = timing.plan(term, seq)
                expected = 0 if not seq else min(300, max(75, int(median(seq[-5:]))))
                self.assertEqual(r["setup_ms"], expected)
                self.assertEqual(r["start_after_ms"], max(0, term - expected))
                self.assertEqual(r["earliest_write_ms"], term)
        for bad in (-1, 0.5, True, None, 60001):
            with self.assertRaises(ValueError):
                timing.plan(bad, [])
            with self.assertRaises(ValueError):
                timing.plan(100, [bad])

    def test_offline_bundle(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            self.assertEqual(
                set(z.namelist()),
                {
                    "DropLease.cjs",
                    "Timing.py",
                    "README.ko.md",
                    "renew-droplease.ko.html",
                },
            )
            self.assertIsNone(z.testzip())
            self.assertNotIn(b"../docs/", z.read("README.ko.md"))
            for k, v in kit.files().items():
                self.assertEqual(z.read(k), v)

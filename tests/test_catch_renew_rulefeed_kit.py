"""Run generated schedules in an empty directory using the distributed interpreter."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_rulefeed_cost as cost
from optional import catch_renew_rulefeed_kit as kit


class RuleFeedKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = kit.bundle()
        with zipfile.ZipFile(io.BytesIO(cls.raw)) as z:
            if (
                len(z.namelist()) != 8
                or z.testzip() is not None
                or any(Path(k).name != k for k in z.namelist())
            ):
                raise ValueError("kit contents")
            cls.files = {k: z.read(k) for k in z.namelist()}

    def cli(self, raw, fail=False):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "FeedBridge.pyz").write_bytes(self.files["FeedBridge.pyz"])
            r = subprocess.run(
                [sys.executable, "-I", "-B", "-S", "FeedBridge.pyz", "Item"],
                cwd=d,
                input=raw,
                capture_output=True,
                check=False,
                timeout=15,
            )
            self.assertEqual(
                (r.returncode, r.stderr), (2, b"hold\n") if fail else (0, b"")
            )
            return list(map(json.loads, r.stdout.splitlines()))

    def test_kit(self):
        self.assertEqual(kit.bundle(), self.raw)
        self.assertEqual(self.files["RuleFeed.html"], kit.SITE.read_bytes())
        self.assertIn(b"](RuleFeed.html)", self.files["사용법.ko.md"])
        for name in ["before", "after", "large"]:
            self.assertEqual(
                self.files[name + ".csv"], kit.exports.frozen()[name].encode()
            )

    @staticmethod
    def ticks(times):
        return b"".join(
            json.dumps({"now": 1956528000000 + 1000 * t, "updates": []}).encode()
            + b"\n"
            for t in times
        )

    def test_current_replaces_removed_moved_and_changed(self):
        raw = self.files["schedule.jsonl"]
        first, second = map(json.loads, raw.splitlines())
        self.assertEqual([len(row["updates"]) for row in (first, second)], [7, 7])
        self.assertEqual(sum("withdraw" in x for x in second["updates"]), 4)
        times = sorted(
            {
                t + d
                for t in [0, 3600, 7200, 10800, 14400, 18000, 19800, 32400, 36000]
                for d in [-1, 0, 600, 601]
            }
        )
        result = self.cli(raw + self.ticks(times))
        self.assertEqual(
            result[:2], [{"recheck": False, "active": 0, "next": 1956528000000}] * 2
        )
        self.assertEqual(
            [t for t, r in zip(times, result[2:], strict=True) if r["recheck"]],
            [a + d for a in [0, 3600, 19800, 36000] for d in [0, 601]],
        )
        self.assertIsNone(result[-1]["next"])
        self.assertEqual(result[-1]["active"], 0)
        self.cli(raw + raw, True)

    def test_only_windows(self):
        for key in ["schedule.jsonl", "large.jsonl"]:
            packets = list(map(json.loads, self.files[key].splitlines()))
            for packet in packets:
                self.assertEqual(set(packet), {"updates", "now"})
                for row in packet["updates"]:
                    self.assertRegex(row["promotionId"], r"^R[1-9][0-9]*$")
                    self.assertIn(row["versionNumber"], ("1", "2"))
                    if "withdraw" in row:
                        self.assertEqual(
                            set(row), {"promotionId", "versionNumber", "withdraw"}
                        )
                        self.assertIs(row["withdraw"], True)
                        continue
                    self.assertEqual(
                        set(row), {"promotionId", "versionNumber", "attributes"}
                    )
                    a = row["attributes"]
                    self.assertEqual(
                        set(a), {"itemIdInclusion", "promotionEffectiveTimePeriod"}
                    )
                    self.assertEqual(a["itemIdInclusion"], ["Item"])
                    self.assertEqual(
                        set(a["promotionEffectiveTimePeriod"]), {"startTime", "endTime"}
                    )

    def test_120_windows_on_both_sides_of_each_change(self):
        times = [3600 * h + d for h in range(120) for d in [-1, 0, 600, 601]]
        actual = self.cli(self.files["large.jsonl"] + self.ticks(times))
        self.assertEqual(len(actual), 481)
        self.assertEqual([r["active"] for r in actual], [0] + [0, 1, 1, 0] * 120)
        self.assertEqual(
            [r["recheck"] for r in actual], [False] + [False, True, False, True] * 120
        )
        self.assertIsNone(actual[-1]["next"])

    def test_skip_and_deadline(self):
        self.assertEqual(cost.pairs(cost.probe([0, 601], [59, 660])), 1)
        self.assertEqual(cost.pairs(cost.probe([0, 601], [60, 660])), 0)
        self.assertEqual(cost.pairs(cost.probe([0, 601], [59, 661])), 0)
        self.assertEqual(cost.probe([0, 601], [601]), [cost.STOP] * 2)
        self.assertEqual(
            cost.probe([0, 601, 3600, 4201], [0, 3610, 4201]),
            [0, cost.STOP, cost.STOP, 0],
        )

    def test_budgets(self):
        observed = cost.evaluate()
        recorded = kit.ROOT / "results/catch-renew-rulefeed-cost.json"
        self.assertEqual(
            json.loads(recorded.read_bytes()), json.loads(json.dumps(observed))
        )
        self.assertEqual(observed["gaps"][12], [106.2, 509.81, 100, 97])
        self.assertEqual(observed["gaps"][120], [4.08, 2894.18, 0, 0])
        self.assertEqual(observed["gaps"][30][-1], 0)
        self.assertEqual(
            [
                observed[k]
                for k in ("csv", "jsonl", "exact_reads", "learned_reads", "early_reads")
            ],
            [49608, 22246, 240, 356, 298],
        )
        for step, mean, all_pass in [(60, 120, 60), (300, 23.6, 59), (600, 11.8, 59)]:
            f = observed["fixed"][step]
            self.assertEqual(f["reads"] * step, 432000)
            self.assertEqual(f["limits"][60][1:], [mean, 120, all_pass])
        for name in ("stale", "quick", "learn"):
            self.assertEqual(observed["moves"][name], [2, 4.08, 7])
        self.assertEqual(observed["moves"]["scan_reads"], [2613, 2894.18, 3158])
        for name in ("scan", "minute", "fresh"):
            self.assertEqual(observed["moves"][name], [120] * 3)

    def test_explicit_gaps_only_affect_selected_hours(self):
        regular = [3600 * h + d for h in range(120) for d in [0, 601]]
        changed = regular[:]
        changed[6] += 2700
        changed[7] += 2700
        confirmed = {h: regular[2 * h : 2 * h + 2] for h in range(120) if h != 3}
        plan = cost.search(changed, 1, confirmed)
        self.assertEqual(plan[:6], regular[:6])
        self.assertEqual(plan[6:52], list(range(10801, 13502, 60)))
        self.assertEqual(plan[52], 14102)
        self.assertEqual(plan[53:], regular[8:])
        self.assertEqual(cost.pairs(cost.probe(changed, plan)), 120)
        confirmed[3] = regular[6:8]
        trusted = cost.search(changed, 1, confirmed)
        self.assertEqual(trusted, regular)
        self.assertEqual(cost.pairs(cost.probe(changed, trusted)), 119)

    def test_forecasts_cannot_see_future_edits(self):
        regular = [3600 * h + d for h in range(120) for d in [0, 601]]
        later = cost.shifts(regular, 100)
        self.assertNotEqual(later, regular)
        for p in range(60):
            for method in (cost.quick, cost.learn):
                self.assertEqual(method(regular, p), method(later, p))
            self.assertEqual(cost.pairs(cost.probe(later, cost.search(later, p))), 120)
        self.assertEqual(cost.learn([120, 721], 1), list(range(1, cost.STOP, 60)))

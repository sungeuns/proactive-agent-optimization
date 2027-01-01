"""Independent brute force, causality, outage and input checks for the schedule planner."""

import json
import subprocess
import sys
import unittest
from itertools import combinations
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from tools import surprise_plan as planner

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = json.loads((ROOT / "examples/surprise/plan.json").read_bytes())


def interval(start, end, signal):
    return {"start": start, "end": end, "signal": signal}


def brute(rows, horizon, margin, budget, mode):
    # Independently consider every integer time and delay, including ties.
    absolute = [(False, t) for t in range(horizon)]
    relative = [(True, t) for t in range(horizon)]
    domain = {
        "fixed": absolute,
        "relative": relative,
        "joint": absolute + relative,
        "retry": relative,
    }[mode]

    def succeeds(row, choice):
        if row["start"] is None:
            return False
        for relative, point in choice:
            if relative:
                if row["signal"] is None:
                    continue
                point += row["signal"]
            if row["start"] <= point and point + margin < row["end"]:
                return True
        return False

    return max(
        sum(succeeds(row, choice) for row in rows)
        for choice in combinations(domain, budget)
        if mode != "retry" or (True, 0) in choice
    )


class SurprisePlan(unittest.TestCase):
    def test_exact_on_small_cohorts(self):
        rng = Random(12478)
        for _ in range(72):
            h = rng.randrange(4, 9)
            latency, reserve = rng.randrange(2), rng.randrange(2)
            budget = rng.randrange(1, min(3, h - latency - reserve) + 1)
            rows = []
            for _ in range(10):
                left = rng.randrange(h)
                signal = rng.choice([None, *range(h)])
                rows.append(interval(left, rng.randrange(left + 1, h + 1), signal))
            rows.append(interval(None, None, 0))
            data = {
                "train": rows,
                "horizon": h,
                "budget": budget,
                "latency": latency,
                "reserve": reserve,
            }
            result = planner.fit(data)["train"]["results"]
            for mode in ("fixed", "relative", "joint", "retry"):
                hits = brute(rows, h, latency + reserve, budget, mode)
                self.assertEqual(result[mode]["hits"], hits)
            self.assertTrue(
                all(v["checks"] <= budget * len(rows) for v in result.values())
            )

    def test_freeze_and_sample(self):
        result = planner.compare(SAMPLE)
        frozen = planner.fit({k: v for k, v in SAMPLE.items() if k != "test"})
        self.assertEqual({k: v for k, v in result.items() if k != "test"}, frozen)
        self.assertEqual(planner.fit(SAMPLE | {"test": object()}), frozen)
        self.assertEqual(
            result["plans"]["joint"], {"fixed": [175000], "after_signal": [35000]}
        )
        self.assertEqual(result["selected_on_train"], "joint")
        self.assertEqual(result["train"]["results"]["joint"]["hits"], 11)
        test = result["test"]
        self.assertEqual(
            (
                test["watches"],
                test["eligible"],
                test["too_short"],
                test["no_signal_eligible"],
            ),
            (12, 11, 1, 2),
        )
        self.assertEqual(
            test["results"]["joint"],
            {
                "hits": 8,
                "missed": 3,
                "checks": 20,
                "gain_vs_fixed": 4,
                "loss_vs_fixed": 1,
            },
        )
        for name, (hits, checks) in {
            "periodic": (2, 22),
            "fixed": (5, 21),
            "immediate": (2, 10),
            "relative": (5, 10),
            "opportunistic": (5, 21),
            "retry": (5, 18),
        }.items():
            score = test["results"][name]
            self.assertEqual((score["hits"], score["checks"]), (hits, checks))

    def test_no_early_signal_and_budget(self):
        frozen = planner.fit(SAMPLE)
        for p in frozen["plans"].values():
            fixed = planner.attempts(SAMPLE, p, None)
            for arrived in (0, 165000, 182000, 300000, 455000, 719999):
                times = planner.attempts(SAMPLE, p, arrived)
                self.assertEqual(
                    [x for x in times if x < arrived], [x for x in fixed if x < arrived]
                )
                self.assertEqual(times, sorted(set(times)))
                self.assertLessEqual(len(times), 2)
        opp = frozen["plans"]["opportunistic"]
        self.assertEqual(planner.attempts(SAMPLE, opp, 182000), [182000, 380000])
        self.assertEqual(planner.attempts(SAMPLE, opp, 1000), [1000, 182000])
        self.assertEqual(planner.attempts(SAMPLE, opp, 395000), [182000, 380000])

    def test_late_response_is_charged_and_only_complete_watches_stop(self):
        config = {"horizon": 100, "latency": 10, "reserve": 5, "budget": 3}
        plan = {"fixed": [5, 7, 15], "after_signal": []}
        watches = [
            interval(5, 21, None),
            interval(5, 20, None),
            interval(7, 23, None),
            interval(None, None, 0),
        ]
        # At 7ms the success of the 5ms quote has not yet been observed.
        self.assertEqual(planner.replay(config, watches, plan), (0b0101, 11))
        empty = planner.compare(config | {"train": watches[3:], "test": watches[3:]})
        self.assertEqual(empty["test"]["eligible"], 0)
        self.assertIsNone(empty["selected_on_train"])
        self.assertEqual(empty["plans"]["joint"], {"fixed": [], "after_signal": []})

    def test_all_601_onsets(self):
        for delay, scores in [
            (-20000, [120, 120, 1, 601, 601, 61, 601]),
            (0, [120, 120, 601, 601, 601, 381, 601]),
            (25000, [120, 120, 601, 0, 60, 381, 601]),
            (None, [120, 120, 0, 0, 60, 120, 0]),
        ]:
            rows = [
                interval(s, s + 120000, None if delay is None else max(s + delay, 0))
                for s in range(0, 600001, 1000)
            ]
            test = planner.compare(SAMPLE | {"test": rows})["test"]
            self.assertEqual([v["hits"] for v in test["results"].values()], scores)

    def test_paired_signal_loss(self):
        rng = Random(20261227)
        cases = []
        for _ in range(4096):
            d = rng.randrange(90, 181)
            s = rng.randrange(721 - d)
            g = max(0, s + rng.randrange(-40, 51))
            cases.append((s * 1000, (s + d) * 1000, g * 1000, rng.randrange(100)))
        for loss, signals, scores in [
            (
                10,
                3688,
                [
                    (1030, 7675),
                    (1100, 7669),
                    (1904, 3686),
                    (2829, 3669),
                    (2957, 7015),
                    (1598, 7665),
                    (3396, 5463),
                ],
            ),
            (
                50,
                2046,
                [
                    (1030, 7675),
                    (1100, 7669),
                    (1041, 2044),
                    (1592, 2033),
                    (1912, 5734),
                    (1375, 7647),
                    (1896, 3044),
                ],
            ),
            (
                90,
                422,
                [
                    (1030, 7675),
                    (1100, 7669),
                    (197, 422),
                    (336, 421),
                    (813, 4429),
                    (1162, 7671),
                    (390, 646),
                ],
            ),
        ]:
            rows = [interval(s, e, None if p < loss else g) for s, e, g, p in cases]
            test = planner.compare(SAMPLE | {"test": rows})["test"]
            self.assertEqual(test["signals"], signals)
            self.assertEqual(
                [(v["hits"], v["checks"]) for v in test["results"].values()], scores
            )

    def test_validation(self):
        for delta in (
            {"budget": 0},
            {"budget": 4},
            {"budget": True},
            {"train": []},
            {"latency": -1},
            {"reserve": 1.5},
            {"reserve": 719999},
            {"train": SAMPLE["train"] * 11},
            {"test": [interval(0, 1, None)] * 8193},
            {"unknown": "secret"},
        ):
            with self.assertRaises(ValueError):
                planner.compare(SAMPLE | delta)
        for row in [
            interval(0, None, 0),
            interval(None, 42, 0),
            interval(False, 1, 0),
            interval(-1, 0, None),
            interval(0, 720001, 0),
            interval(1, 1, 2),
            interval(0, 1, 720000),
            interval(0, 1, 1) | {"id": "secret"},
        ]:
            with self.assertRaises(ValueError):
                planner.compare(SAMPLE | {"test": [row]})
        with self.assertRaises(ValueError):
            planner.unique([("end", 1), ("end", 2)])

    def test_cli(self):
        cmd = [sys.executable, "-B", "-m", "tools.surprise_plan"]
        good = subprocess.run(
            cmd + ["examples/surprise/plan.json", "--fit"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(good.stdout), planner.fit(SAMPLE))
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.json"
            for raw in (b" " * (planner.LIMIT + 1), b"invalid-secret", b"\xff"):
                p.write_bytes(raw)
                bad = subprocess.run(
                    cmd + [str(p)], cwd=ROOT, capture_output=True, check=False
                )
                self.assertEqual(bad.returncode, 2)
                self.assertNotIn(b"invalid-secret", bad.stderr)
                self.assertFalse(bad.stdout)

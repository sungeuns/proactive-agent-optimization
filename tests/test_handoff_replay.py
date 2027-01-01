"""Check the frozen paired replay against a small, independent rank/time model."""

import json
import unittest
from collections import Counter
from itertools import accumulate
from pathlib import Path

from optional import handoff_replay as replay

RESULTS = Path(__file__).resolve().parents[1] / "results"
# A/B/C: highest-ranked affordable product. '-' means fees exclude all three.
# X and U distinguish unavailable goods and a unit increase from a fee change.
STATES = {
    "stable": "AA",
    "waive": "BA",
    "raise": "AB",
    "pair": "CC",
    "block": "A-",
    "open": "-A",
    "above": "--",
    "stock": "AX",
    "unit": "AU",
}
CUT = {"early": -1, "start": 0, "list": 1, "address": 2, "add": 3, "final": 4}
ARMS = ("html", "next", "label", "list", "cart")


def best(state):
    return state if state in "ABC" else None


def model(trace, scene, stage, mode, ready=3000, change=2500, render=True):
    """Request state is fixed at dispatch. No production decoders or shop used."""
    prefix = list(accumulate(trace["waits"], initial=0))
    cut = CUT[stage]
    hold = max(ready - prefix[cut], 0) if cut >= 0 else 0
    starts = [prefix[i] + (hold if 0 <= cut <= i else 0) for i in range(5)]
    ends = [s + d for s, d in zip(starts, trace["waits"], strict=True)]
    shown_at = max(ready, ends[-1]) + (trace["render"] if render else 0)

    def state(t):
        return STATES[scene][int(t >= change)]

    public, _, panel, add, last = map(state, starts)
    wanted = best(state(ready))
    actual = best(state(shown_at))

    def finish(calls, result, item=None):
        displayed = item is not None
        same_frame = displayed and item == actual
        return {
            "calls": calls,
            "address": int(calls >= 3),
            "opportunity": int(wanted is not None),
            "shown": int(displayed),
            "right": int(same_frame and item == wanted),
            "wrong": int(displayed and not same_frame),
            "changed_correct": int(same_frame and item != wanted),
            "silent": int(not displayed and wanted is None),
            "late": int(result == "late"),
            "rejected": int(result == "reject"),
            "ms": shown_at if displayed else 0,
        }

    if public == "X" and mode != "html":
        return finish(1, "reject")
    if public == "U" or (mode != "html" and ends[0] > 5000):
        return finish(1, "empty")
    pick = best(public) if mode in ("label", "list") else "A"
    if pick is None:
        return finish(1, "empty")
    if mode == "cart":
        if panel in "XU":
            return finish(3, "reject")
        pick = best(panel)
        if not pick or ends[2] > 5000:
            return finish(3, "empty")
    if add == "X":
        return finish(4, "reject")
    if not best(add) or add > pick:
        return finish(4, "above")
    if not best(last) or last > pick:
        return finish(5, "reject")
    if mode == "cart" and (last != pick or ends[-1] > 5000):
        return finish(5, "not_first")
    if shown_at > 5000:
        return finish(5, "late")
    return finish(5, "shown", pick)


def aggregate(traces, stage, mode, **kwargs):
    scenes = {}
    total = Counter()
    for scene in STATES:
        counts = Counter()
        for trace in traces:
            counts.update(model(trace, scene, stage, mode, **kwargs))
        scenes[scene] = dict(counts)
        total.update(counts)
    return {"total": dict(total), "by_scene": scenes}


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((RESULTS / "handoff-replay.json").read_bytes())
        cls.traces = cls.report["traces"]

    def test_source_selection_and_frame_intervals(self):
        cases = json.loads((RESULTS / "packing-live.json").read_bytes())["cases"]
        rows = {}
        gaps = []
        for name, case in cases.items():
            lane = case["lanes"]["cart"]
            tick = lane["tick"]["result"]
            traffic = tick["traffic"]
            if len(traffic) != 5:
                continue
            waits = [end - start for start, end, *_ in traffic]
            self.assertTrue(all(w > 0 for w in waits))
            gaps.append(traffic[-1][1] - traffic[0][0] - sum(waits))
            lag = None
            if tick["alerts"]:
                (alert,) = tick["alerts"]
                ticks = lane["frames"]["ticks"]
                states = lane["frames"]["states"]
                first = next(i for i, token in states if token == alert["sku"][-1])
                self.assertGreater(first, 0)
                checked = alert["checked"] - case["epoch"]
                self.assertLessEqual(traffic[-1][1], alert["checked"])
                self.assertGreaterEqual(ticks[first - 1], checked)
                lag = ticks[first] - checked
            rows[name] = {"case": name, "waits": waits, "lag": lag}
        self.assertEqual(
            (len(cases), len(rows), min(gaps), max(gaps)), (13, 10, 11, 1024)
        )
        delays = sorted(row["lag"] for row in rows.values() if row["lag"] is not None)
        self.assertEqual(delays, [28, 30, 31, 40, 41, 42, 42, 42, 53])
        for row in rows.values():
            row["render"] = row["lag"] if row["lag"] is not None else delays[4]
        self.assertEqual(self.traces, list(rows.values()))
        self.assertEqual(self.traces, replay.timings())

    def test_paired_design(self):
        self.assertEqual(set(self.report), {"main", "traces", "zero_lag", "timing"})
        self.assertEqual(set(replay.SCENES), set(STATES))
        self.assertEqual(replay.POSITIONS, CUT)
        self.assertEqual(set(replay.MODES), set(ARMS))
        self.assertEqual(len(self.traces) * len(STATES), 90)
        # A refusal can also be correct silence. The two totals must not be added.
        stock = self.report["main"]["address"]["cart"]["by_scene"]["stock"]
        self.assertEqual(
            (stock["silent"], stock["rejected"], stock["calls"]), (10, 10, 30)
        )

    def test_all_main_cells(self):
        self.assertEqual(set(self.report["main"]), set(CUT))
        for stage, arms in self.report["main"].items():
            self.assertEqual(set(arms), set(ARMS))
            for mode, obs in arms.items():
                with self.subTest(stage=stage, mode=mode):
                    self.assertEqual(obs, aggregate(self.traces, stage, mode))
                    totals = obs["total"]
                    self.assertEqual(totals["opportunity"], 50)
                    self.assertEqual(totals["right"] + totals["wrong"], totals["shown"])
                    self.assertLessEqual(totals["silent"], 40)
                    self.assertLessEqual(totals["calls"], 450)

    def test_all_sensitivity_cells(self):
        times = {
            (a, b)
            for a in (0, 1500, 3000, 4000, 4500)
            for b in (0, 750, 1750, 2500, 3250, 3900, 4300, 4750)
        }
        grid = self.report["timing"]
        self.assertEqual(set(grid), {f"{a}-{b}" for a, b in times})
        for ready, change in times:
            row = grid[f"{ready}-{change}"]
            self.assertEqual(set(row), set(CUT))
            for stage, counts in row.items():
                with self.subTest(ready=ready, change=change, stage=stage):
                    expected = aggregate(
                        self.traces, stage, "cart", ready=ready, change=change
                    )["total"]
                    self.assertEqual(counts, expected)
                    self.assertEqual(
                        counts["opportunity"], 50 if change <= ready else 70
                    )
                    self.assertEqual(
                        counts["shown"],
                        counts["right"] + counts["wrong"] + counts["changed_correct"],
                    )
        self.assertEqual(
            grid["3000-2500"], {s: self.report["main"][s]["cart"]["total"] for s in CUT}
        )
        self.assertEqual(
            len({tuple(sorted(c.items())) for c in grid["0-750"].values()}), 1
        )

    def test_zero_render_and_hidden_expiry(self):
        self.assertEqual(
            self.report["zero_lag"],
            {s: aggregate(self.traces, s, "cart", render=False)["total"] for s in CUT},
        )
        # Twenty-five misses are already filtered before the final 'late' metric.
        with_lag = self.report["main"]["start"]["cart"]["total"]
        ideal = self.report["zero_lag"]["start"]
        self.assertEqual(
            (with_lag["right"], with_lag["late"], ideal["right"], ideal["late"]),
            (15, 10, 25, 0),
        )

    def test_real_decoders_against_oracle(self):
        for scene in STATES:
            for stage in CUT:
                for arm in ARMS:
                    with self.subTest(scene=scene, stage=stage, arm=arm):
                        args = (self.traces[0], scene, stage, arm)
                        self.assertEqual(replay.once(*args), model(*args))

    def test_delayed_display_can_reverse_the_ranking(self):
        row = self.report["timing"]["3000-3900"]
        self.assertEqual((row["address"]["right"], row["address"]["wrong"]), (20, 35))
        self.assertEqual((row["early"]["right"], row["early"]["wrong"]), (70, 0))
        # Correct at the first shown frame, but not the original ready-time goal.
        after = self.report["timing"]["3000-3250"]["list"]
        self.assertEqual(
            (after["right"], after["changed_correct"], after["wrong"]), (20, 21, 0)
        )

    def test_boundary_dispatch_change_and_frame(self):
        trace = {"waits": [400] * 5, "render": 40}

        def single(scene, stage, change=2500, **extra):
            args = (trace, scene, stage, "cart")
            got = replay.once(*args, change=change, **extra)
            self.assertEqual(got, model(*args, change=change, **extra))
            return got

        self.assertEqual(single("stable", "address")["ms"], 4240)
        self.assertEqual(single("stable", "address", ready=3760)["ms"], 5000)
        self.assertEqual(single("stable", "address", ready=3761)["late"], 1)
        self.assertEqual(single("stable", "address", ready=3801)["late"], 0)
        self.assertEqual(single("raise", "address", 3000)["right"], 1)
        self.assertEqual(single("raise", "address", 3001)["shown"], 0)
        self.assertEqual(single("stock", "address", 4240)["wrong"], 1)
        self.assertEqual(single("stock", "address", 4241)["right"], 1)
        self.assertEqual(single("open", "address", 3000)["opportunity"], 1)
        self.assertEqual(single("open", "list", 3300)["changed_correct"], 1)
        self.assertEqual(single("stock", "early")["ms"], 3040)

"""Run the actual frame report grader in Node against the Python display CLI."""

import json
import random
import subprocess
import unittest
from collections import Counter
from pathlib import Path

from pilot.display_cli import compare, load, single_timely

ROOT = Path(__file__).resolve().parents[1]
DRIVER = r"""
const assert = require("node:assert/strict");
const studies = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const boards = studies.map(study => {
  const text = study.plan.map(p =>
    [p.id,p.start,p.end,Number(p.eligible),p.revoked??"-"].join(",")).join("\n");
  const plan = parsePlan(text);
  assert.deepStrictEqual(plan, study.plan);
  const gap = number(String(study.max_gap));
  const board = summarize({...study, plan, max_gap:gap});
  const index = new Map(study.observations.map(r => [r.id+r.arm, r.samples]));
  const missions = new Map(plan.map(p => [p.id, p]));
  for (const row of board.rows) {
    const {id,arm,size,notes,...result} = row;
    const samples = index.get(id+arm);
    assert.deepStrictEqual(assess(missions.get(id), samples, gap), {...result,notes});
    delete row.notes;
  }
  return board;
});
process.stdout.write(JSON.stringify(boards));
"""


def node_boards(studies):
    template = (ROOT / "tools/frame-report.tpl").read_text(encoding="utf-8")
    start = template.index("const $ =")
    end = template.index("const labels=", start)
    result = subprocess.run(
        ["node", "-e", '"use strict";\n' + template[start:end] + DRIVER],
        input=json.dumps(studies).encode(),
        capture_output=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise AssertionError(result.stderr.decode())
    return json.loads(result.stdout)


def add_pair(study, a, b, *, start=0, end=100, eligible=True, revoked=None):
    mission = {
        "id": f"P{len(study['plan'])}",
        "start": start,
        "end": end,
        "eligible": eligible,
        "revoked": revoked,
    }
    study["plan"].append(mission)
    for arm, samples in (("A", a), ("B", b)):
        if samples is not None:
            study["observations"].append(dict(mission, arm=arm, samples=samples))


def random_study(rng, gap):
    study = {"plan": [], "observations": [], "max_gap": gap}
    for _ in range(100):
        start = rng.choice((0, -1, 10**14, -(10**14), rng.randint(-1000, 1000)))
        end = start + rng.choice((1, 2, gap, 2 * gap, 899999, 900000, 900001, 1800000))
        revoked = rng.choice(
            (
                None,
                None,
                None,
                start - 1,
                start,
                start + 1,
                (start + end) // 2,
                end - 1,
                end,
                end + 1,
            )
        )
        times = {start - gap, start - 1, start, start + 1, end - 1, end, end + 1}
        if revoked is not None:
            times.update((revoked - 1, revoked, revoked + 1))
        if end - start >= 899999:
            times.update((start + 899999, start + 900000, start + 900001))
        times.add(rng.randint(start, end))
        traces = []
        for _arm in "AB":
            if rng.random() < 0.06:
                traces.append(None)
                continue
            mode = rng.randrange(5)
            samples = []
            for t in sorted(times):
                if mode >= 2 and rng.random() < 0.25:
                    continue
                if mode == 0:
                    state = "blank"
                elif mode == 1:
                    state = "exact" if t > start else "blank"
                else:
                    state = rng.choice(("blank", "blank", "exact", "unknown", "wrong"))
                samples.append([t, state])
            traces.append(samples)
        add_pair(
            study,
            *traces,
            start=start,
            end=end,
            eligible=rng.random() < 0.8,
            revoked=revoked,
        )
    rng.shuffle(study["observations"])
    return study


class FrameEquivalence(unittest.TestCase):
    def check_study(self, study, board):
        raw = json.dumps(study).encode()
        report = compare(raw)
        missions, traces = load(raw)
        self.assertEqual(board["n"], report["eligible_pairs"])
        self.assertEqual(
            board["missing"], sum(r["missing"] for r in report["arms"].values())
        )
        for key in ("frames", "unknown", "wrong"):
            label = "samples" if key == "frames" else key
            self.assertEqual(
                board[key], sum(r["counts"][label] for r in traces.values())
            )

        rows = board["rows"]
        self.assertEqual(
            [(r["id"], r["arm"]) for r in rows],
            [(code, arm) for code in missions for arm in "AB"],
        )
        for row in rows:
            code, arm = row["id"], row["arm"]
            mission = missions[code]
            trace = traces.get((code, arm))
            start, end, revoked = mission["start"], mission["end"], mission["revoked"]
            stop = end if revoked is None else min(end, revoked)
            target = mission["eligible"] and start < stop
            self.assertEqual(row["target"], target, row)
            brackets = trace["brackets"] if trace else []
            self.assertEqual(
                row["episodes"], [[b["after"], b["by"]] for b in brackets], row
            )
            self.assertEqual(row["size"], trace["counts"]["samples"] if trace else 0)
            if target:
                expected = single_timely(trace, min(start + 900000, stop))
            elif trace is None:
                expected = "missing"
            elif brackets:
                expected = "alert_sampled"
            else:
                expected = "sampled_blank" if trace["coverage"] else "unknown"
            self.assertEqual(row["outcome"], expected, (mission, trace, row))

        for arm, result in report["arms"].items():
            counts = result["single_timely"]
            self.assertEqual(
                board["arms"][arm], {k: counts[k] for k in ("hit", "unknown")}
            )
            controls = Counter(
                r["outcome"] for r in rows if r["arm"] == arm and not r["target"]
            )
            self.assertEqual(controls, result["controls"])

    def test_boundary_episodes_and_missing_controls(self):
        baseline = [[-1, "blank"], [0, "blank"]]
        short = {"plan": [], "observations": [], "max_gap": 100}
        add_pair(short, None, None)
        add_pair(short, [], None)
        add_pair(
            short,
            baseline + [[100, "blank"]],
            [[-1, "blank"], [0, "exact"], [100, "blank"]],
        )
        add_pair(
            short,
            baseline + [[99, "exact"], [100, "exact"]],
            baseline + [[100, "blank"], [101, "exact"]],
        )
        add_pair(
            short,
            baseline + [[49, "exact"], [50, "exact"], [100, "exact"]],
            baseline + [[50, "exact"], [100, "blank"]],
            revoked=50,
        )
        add_pair(
            short,
            baseline + [[50, "blank"], [51, "exact"]],
            baseline + [[50, "unknown"], [100, "blank"]],
            revoked=50,
        )
        add_pair(
            short,
            baseline + [[1, "exact"], [2, "blank"], [3, "exact"]],
            baseline + [[1, "exact"], [2, "unknown"], [3, "exact"]],
        )
        add_pair(short, [[-2, "blank"], [-1, "exact"]], [[0, "wrong"]])
        add_pair(
            short,
            [[-100, "blank"], [0, "blank"], [100, "blank"]],
            [[-101, "blank"], [0, "blank"], [100, "blank"]],
        )
        # Translate the same revocation episode across zero and both clock extremes.
        for t in (-999999999999998, -50, 0, 999999999999899):
            before = [[t - 1, "blank"], [t, "blank"]]
            add_pair(
                short,
                before + [[t + 49, "exact"], [t + 50, "exact"], [t + 100, "blank"]],
                before + [[t + 50, "blank"], [t + 51, "exact"], [t + 100, "blank"]],
                start=t,
                end=t + 100,
                revoked=t + 50,
            )
        controls = {"plan": [], "observations": [], "max_gap": 100}
        add_pair(controls, [], None, eligible=False)
        add_pair(
            controls, baseline + [[100, "blank"]], baseline + [[1, "exact"]], revoked=0
        )
        add_pair(controls, [[0, "unknown"]], baseline + [[1, "wrong"]], revoked=-1)
        long = {"plan": [], "observations": [], "max_gap": 900000}
        add_pair(
            long,
            baseline + [[899999, "exact"], [900010, "blank"]],
            baseline + [[900000, "exact"], [900010, "blank"]],
            end=900010,
        )
        add_pair(
            long,
            baseline + [[900000, "blank"], [900001, "exact"]],
            baseline + [[899999, "blank"], [900001, "exact"]],
            end=900010,
        )
        sample = json.loads((ROOT / "pilot/sample-display.json").read_bytes())
        studies = [sample, short, controls, long]
        for study, board in zip(studies, node_boards(studies), strict=True):
            self.check_study(study, board)

    def test_seeded_virtual_traces(self):
        rng = random.Random(812401)
        studies = [
            random_study(rng, gap) for gap in (1, 10, 100, 900000, 900001, 1800000) * 5
        ]
        count = sum(
            bool(row["samples"]) for study in studies for row in study["observations"]
        )
        self.assertGreaterEqual(count, 5000)
        for index, (study, board) in enumerate(
            zip(studies, node_boards(studies), strict=True)
        ):
            with self.subTest(study=index, gap=study["max_gap"]):
                self.check_study(study, board)

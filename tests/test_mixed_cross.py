"""Run with python3 -B tests/test_mixed_cross.py in the checkout or extracted kit."""

import json
import random
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import mixed_agent as agent

sys.path.pop(0)

CREATED = 1_800_000_000
MARKETS = ("KR-KRW", "JP-JPY", "MY-MYR", "US-USD", "DE-EUR")
NODE = """
const {review} = require("./tools/when.js");
const {compare} = require("./tools/mixed.js");
const {timer} = require("./tools/when_agent.cjs");
const cases = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const results = cases.map(([text, grant, at, steps, saved]) => {
  const original = timer(text, grant);
  const first = original.advance(at);
  const resumed = timer(text, grant, saved);
  const events = steps.map(t => resumed.advance(t));
  const choices = ["hold", "buffer"].includes(grant.strategy) ? compare(text, grant) : null;
  return {review: review(text, grant), choices, times: original.times,
          first, saved: original.checkpoint(), events, final: resumed.checkpoint()};
});
process.stdout.write(JSON.stringify(results));
"""


def make_case(rng, strategy, index, large=False):
    country, currency = rng.choice(MARKETS).split("-")
    scope = {"store": "shop", "country": country, "currency": currency, "edition": "v1"}
    if strategy in ("hold", "buffer"):
        slots = [CREATED + day * 86400 for day in range(1, 15)]
        budget = 2 if large else 1 + (index // 4) % 2
    else:
        size = 1024 if large else rng.randint(1, 48)
        slots = sorted(rng.sample(range(CREATED + 1, CREATED + size * 8), size))
        budget = 32 if large else rng.randint(0, min(32, size))

    # Probe both sides of each boundary, including expiration at exactly reserve.
    reserve = rng.randint(1, 20)
    rows = []
    for i in range(2000 if large else rng.randint(1, 32)):
        start = max(CREATED + 1, rng.choice(slots) + rng.randint(-1, 1))
        end = max(start + 1, rng.choice(slots) + reserve + rng.randint(-1, 1))
        rows.append([f"P{i}", start, end])
    notice = {"v": "when-1", "scope": scope, "created": CREATED, "windows": rows}
    text = json.dumps(notice, separators=(",", ":"))
    items = [sku for sku, _, _ in rows if rng.random() < 0.8]
    if len(items) < 2000:
        items.append("absent")
    rng.shuffle(items)
    grant = {
        "scope": dict(rng.sample(list(scope.items()), len(scope))),
        "created": CREATED,
        "registeredAt": CREATED - 60,
        "until": slots[-1] + reserve + 60,
        "approved": True,
        "items": items,
        "slots": slots,
        "budget": budget,
        "reserve": reserve,
        "slack": rng.randrange(reserve) if strategy in ("hold", "buffer") else 0,
        "strategy": strategy,
        "preferStarts": bool(index % 3),
        "localId": f"owner-{index}",
    }
    watch = agent.timer(text, grant)
    due = watch.times[0] if watch.times else slots[0]
    at = (CREATED, due, due + grant["slack"], due + grant["slack"] + 1)[index % 4]
    first = watch.advance(at)
    # Retry the same tick immediately, then simulate sleep and deadline closure.
    steps = [
        at,
        max(at, rng.choice(slots)),
        max(at, slots[-1]),
        grant["until"] - reserve,
    ]
    return [text, grant, at, steps, watch.checkpoint()], first, list(watch.times)


class CrossRuntime(unittest.TestCase):
    def test_schedule_and_resume(self):
        rng = random.Random(81701)
        cases = [
            make_case(rng, strategy, index)
            for strategy in ("announced", "spread", "hold", "buffer")
            for index in range(250)
        ]
        cases.extend(make_case(rng, s, 251, large=True) for s in ("announced", "hold"))
        run = subprocess.run(
            ["node", "-e", NODE],
            cwd=ROOT,
            input=json.dumps([case for case, _, _ in cases]),
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        for case, js in zip(cases, json.loads(run.stdout), strict=True):
            (text, grant, _, steps, saved), first, times = case
            with self.subTest(strategy=grant["strategy"], owner=grant["localId"]):
                self.assertEqual(agent.review(text, grant), js["review"])
                if grant["strategy"] in ("hold", "buffer"):
                    self.assertEqual(agent.compare(text, grant), js["choices"])
                self.assertEqual(times, js["times"])
                self.assertEqual(first, js["first"])
                self.assertEqual(saved, js["saved"])
                # Node resumed the Python state. Resume Node's state in Python.
                resumed = agent.timer(text, grant, js["saved"])
                events = [resumed.advance(t) for t in steps]
                self.assertEqual(events, js["events"])
                self.assertEqual(resumed.checkpoint(), js["final"])
                reads = [e["due"] for e in [first, *events] if e["state"] == "read"]
                self.assertEqual(reads, sorted(set(reads)))
                self.assertLessEqual(len(reads), grant["budget"])
                self.assertEqual(events[-1], {"state": "closed"})


if __name__ == "__main__":
    unittest.main()

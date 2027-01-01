"""Fresh holdout for the per-product time-shift experiment."""

import json
import random
import sys
from collections import Counter

from tools import offerwatch_catch_window_jitter as jitter

from . import catch_window as trial

w, need = trial.w, trial.need
FILE = trial.ROOT / "results/measured/catch-window-jitter.json"
PLAN = trial.ROOT / "research/catch-window-jitter-plan.ko.md"
SCENES = ("stable", "late", "shift", "wide")
METHODS = {"exact": [0], "lag": [0, 1], "range": [-2, -1, 0, 1, 2]}
SEEDS = (24002, 24003)
PERIOD = 60000
BASE = 1800000000000


def sources():
    return [
        trial.sources(),
        trial.digest(PLAN),
        trial.digest(__file__),
        trial.digest(jitter.__file__),
    ]


def measure():
    data = {}
    slots = [BASE + PERIOD * i for i in range(24)]
    for seed in SEEDS:
        rand = random.Random(seed)
        data[str(seed)] = {}
        for shape in ("uniform", "cluster"):
            scores = {
                s: {k: Counter() for k in (*METHODS, "regular", "oracle")}
                for s in SCENES
            }
            data[str(seed)][shape] = scores
            for _ in range(240):
                centers = rand.sample(range(24), 3)
                bounds = []
                for _item in range(24):
                    a = (
                        rand.randrange(24)
                        if shape == "uniform"
                        else max(0, min(23, rand.choice(centers) + rand.randint(-1, 1)))
                    )
                    bounds.append((a, min(23, a + rand.randrange(5))))
                rows = trial.rows(bounds, BASE, PERIOD)
                p = trial.policy(rows, slots, 2)
                plans = {"regular": trial.regular(24, 2)}
                for name, offsets in METHODS.items():
                    advice = jitter.forecast(rows, p, [t * PERIOD for t in offsets])
                    plans[name] = tuple(slots.index(t) for t in advice["times_ms"])
                    if name == "exact":
                        need(plans[name] == w.points(trial.masks(bounds, range(24)), 2))
                for scene in SCENES:
                    delta = {"stable": 0, "late": 1, "shift": 2, "wide": 4}[scene]
                    shifts = [
                        rand.randint(-delta, delta) if delta > 1 else delta
                        for _ in bounds
                    ]
                    ms = trial.masks(
                        [
                            (a + d, z + d)
                            for (a, z), d in zip(bounds, shifts, strict=True)
                        ],
                        range(24),
                    )
                    plans["oracle"] = w.points(ms, 2)
                    ref = trial.covered(ms, plans["exact"])
                    for name, points in plans.items():
                        hit = trial.covered(ms, points)
                        scores[scene][name].update(
                            hits=hit,
                            carts=hit,
                            visits=len(points),
                            win=int(hit > ref),
                            loss=int(hit < ref),
                            tie=int(hit == ref),
                        )
    return json.loads(w.encode({"sources": sources(), "scores": data}))


def verify(doc):
    need(doc["sources"] == sources())
    need(set(doc["scores"]) == set(map(str, SEEDS)))
    for data in doc["scores"].values():
        need(set(data) == {"uniform", "cluster"})
        for table in data.values():
            need(set(table) == set(SCENES))
            for scene, cell in table.items():
                need(set(cell) == {"regular", "oracle", *METHODS})
                need(cell["exact"]["tie"] == 240 and cell["oracle"]["loss"] == 0)
                for s in cell.values():
                    w.fields(s, "hits", "visits", "carts", "win", "tie", "loss")
                    need(all(type(v) is int and v >= 0 for v in s.values()))
                    need(
                        s["win"] + s["tie"] + s["loss"] == 240
                        and s["hits"] == s["carts"] <= cell["oracle"]["hits"] <= 5760
                    )
                    need(s["visits"] <= 480)
                    if scene == "stable":
                        need(not s["win"])
    return doc["scores"]


def totals(scores, scene):
    return {
        m: sum(
            (Counter(t[scene][m]) for pair in scores.values() for t in pair.values()),
            Counter(),
        )
        for m in (*METHODS, "regular", "oracle")
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        m = measure()
        verify(m)
        if sys.argv[1] == "--measure":
            with FILE.open("x") as f:
                print(w.encode(m), file=f)
        else:
            need(m == json.loads(FILE.read_bytes()))
    scores = verify(json.loads(FILE.read_bytes()))
    for scene in SCENES:
        print(
            scene,
            {
                k: (v["hits"], v["win"], v["loss"])
                for k, v in totals(scores, scene).items()
            },
        )

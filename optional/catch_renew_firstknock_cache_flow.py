"""Model static marker collisions on the real FirstPage save clock."""

import json
from bisect import bisect_right
from itertools import pairwise
from pathlib import Path

from . import catch_renew_firstknock_cache_live as lab

need = lab.need
FLOW = lab.ROOT / "results/measured/catch-renew-firstpage-flow.json"
PIN = "f44f50a8580ebcbf9a8d7f8223cf94bda62c9f593166ba104dd3575acaded29b"
PLAN = lab.ROOT / "research/catch-renew-firstknock-cache-flow-plan.ko.md"
ARMS = ("full", "fixed", "digits", "pad2", "pad8", "force4")
PERIODS = (50, 100, 150, 250, 350)


def size(arm, index):
    if arm == "digits":
        return len(str(index))
    return 3 + (index + 100) % {"pad2": 2, "pad8": 8}.get(arm, 1)


def count(times, rank, period):
    hits = dict.fromkeys(ARMS, 0)
    deadline = times[rank - 1] + 350
    for phase in range(period):
        # At least one second since the previous write, so the first poll sees a new tag.
        active = {k: ((times[0] - 1000) // 1000, size(k, 0)) for k in ARMS}
        for n, t in enumerate(range(times[0] + phase, deadline, period), 1):
            count = bisect_right(times, t)
            at = times[count - 1] // 1000
            for key in list(active):
                tag = (at, size(key, count))
                force = key == "full" or (key == "force4" and n % 4 == 0)
                if force or tag != active[key]:
                    active[key] = tag
                    if count >= rank:
                        hits[key] += 1
                        del active[key]
            if not active:
                break
    return hits


def replay():
    raw = FLOW.read_bytes()
    need(lab.digest(raw) == PIN)
    trials = [
        r for s in json.loads(raw)["stores"] for r in s["rows"] if r["state"] == "ok"
    ]
    need(len(trials) == 24)
    same = 0
    for r in trials:
        times = r["times"]
        need(
            times == sorted(times)
            and len(times) == 101
            and 1 <= r["rank"] <= 101
            and r["limit"] == 350
        )
        same += sum(a // 1000 == b // 1000 for a, b in pairwise(times))
    results = {}
    for p in PERIODS:
        cases = [count(r["times"], r["rank"], p) for r in trials]
        hits = {k: sum(row[k] for row in cases) for k in ARMS}
        need(hits["full"] == len(trials) * p)
        results[str(p)] = {
            "hits": hits,
            "pairs": p * len(trials),
            "fixedNever": sum(row["fixed"] == 0 for row in cases),
            "each": cases,
        }
    return {
        "input": PIN,
        "plan": lab.digest(PLAN.read_bytes()),
        "model": lab.digest(Path(__file__).read_bytes()),
        "runs": len(trials),
        "successive": 2400,
        "sameSecond": same,
        "periods": results,
    }

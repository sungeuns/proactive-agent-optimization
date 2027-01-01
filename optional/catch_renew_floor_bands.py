"""Verify estimate-only priority queues against every scheduled release and receipt."""

import json
import sys
from itertools import product

from . import catch_renew_floor as s
from . import catch_renew_floor_bands_capture as capture
from . import catch_renew_floor_spread_capture as follow
from .catch_renew_floor import MS, N, need, same, sha

PIN = "18e66ed5110b13d592977dc1703745ca0b58bd00554bda5e41fb64be0bccdc9b"
OUT = capture.OUT.with_name("catch-renew-floor-bands.json")
FOLLOW = "d92313aea42f2bf8937fdb50511a3d628d497aa8d60822e10003ffa3946d28ce"


def read(second=False):
    lab = follow if second else capture
    data = lab.OUT.read_bytes()
    need(sha(data) == (FOLLOW if second else PIN))
    r = json.loads(data)
    need(r["sources"] == lab.sources())
    return r["shop"]


def slot(arm, missing, i):
    if arm == "stagger" and missing > 950:
        return 392 + i * 391 // (N - 1)
    if arm in ("bands", "stagger"):
        tier = sum(missing >= 2**k for k in range(13))
        return tier * 28 + i % 28
    return i * 391 // (N - 1) + 450 * int(arm == "later" and missing > 0)


def admission(r, budgets):
    requests = r["requests"]
    need(len(requests) == len(r["decisions"]) == N)
    timers = []
    prev = 0
    for i, (who, delay, at) in enumerate(r["decisions"]):
        expected = slot(r["arm"], 99000 + r["error"] - budgets[i], i)
        need(i == who and delay == expected and type(at) is int and prev <= at)
        timers.append((max(at, (100 + expected) * MS), i))
        prev = at
    for (t, i), (who, v, arrived) in zip(sorted(timers), requests, strict=True):
        need((who, v) == (i, 1) and type(arrived) is int and arrived >= max(t, prev))
        prev = arrived
    return s.peak100(requests)


def audit(second):
    meta = read(second)
    s.installation(meta)
    metrics = iter(meta["metrics"])
    rows = []
    keys = list(product((0, 1, 100, 500), ("spread", "later", "bands")))
    if second:
        keys = list(product((0, 1, 100, 500, 951, 1000), ("bands", "stagger")))
    for index, (r, (error, arm)) in enumerate(
        zip(meta["runs"], keys + keys[::-1], strict=True)
    ):
        seed = (4 if second else 2) + index // len(keys)
        need(
            r["seed"] == seed
            and r["scene"] == "bands"
            and r["fmt"] == ("html" if seed in (2, 5) else "ld")
        )
        need((error, arm) == (r["error"], r["arm"]))
        s.listed(r, offset=error)
        caps, old = s.population("rare", seed)
        peak = admission(r, caps)
        summary = s.score(r, seed, metrics, caps, old, peak, None)
        del summary["shop"]
        rows.append(
            summary
            | {
                "seed": seed,
                "error": error,
                "readyMs": round(r["decisions"][-1][-1] / MS, 2),
            }
        )
    need(next(metrics, None) is None)
    return rows


def payload():
    return {"source": PIN, "follow": FOLLOW, "results": audit(False) + audit(True)}


def main():
    data = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(data, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), data, "ordering results changed")
    print(len(data["results"]), "additional waves checked", sha(OUT.read_bytes()))


if __name__ == "__main__":
    main()

"""Offline sensitivity to an independent merchant feed on a wall-clock schedule."""

import json
import sys

from . import catch_renew_handoff as lab
from .catch_renew_dispatch import need, sha

PIN = "8945d674f87bd8081d74bb889aaa55b019ba7c9f9b88acdcac3c075f2a4ef838"
PLAN = lab.capture.ROOT / "research/catch-renew-handoff-sweep-plan.ko.md"
OUT = lab.OUT.with_name("catch-renew-handoff-sweep.json")
PERIODS = (100, 250, 500, 1000, 2000, 5000, 10000)
LATENCY = (0, 250, 1000)


def next_tick(ready, phase, period):
    return ready + (phase - ready) % period


def calls(start, end, phase, period):
    # Half-open observation interval. Include empty and off-sale queries.
    first = next_tick(start, phase, period)
    return max(0, (end - first + period - 1) // period)


def observations(shop, mode):
    rows = lab.audit(shop, mode)
    shots = []
    costs = []
    for i, c in enumerate(shop["runs"]):
        guard = [r for r in c["lanes"] if r["method"] == "guard"]
        costs.extend(
            (r["issued"][0] - r["published"] + lab.MS - 1) // lab.MS
            for r in guard
            if r["issued"]
        )
        pair = [r for r in rows[i * 10 : i * 10 + 10] if r["method"] == "guard"]
        need(len(pair) == 2 and {r["format"] for r in pair} == {"html", "json"})
        if pair[0]["expected"]:
            missed = all(r["outcome"] == "miss" and not r["issued"] for r in pair)
            # Use the first full millisecond after the PHP job completed.
            shots.append((c["final"]["end"] + 1, c["expiry"] - 1450, missed))
    return (
        (shop["runs"][0]["rise"]["start"], shop["runs"][-1]["expiry"]),
        shots,
        max(costs),
    )


def stats(values):
    return {"minimum": min(values), "sum": sum(values), "maximum": max(values)}


def assess(stores, period, lag, reserve):
    added = []
    eligible = []
    volume = []
    for phase in range(period):
        count = gain = cost = 0
        for (start, end), events, _ in stores:
            cost += calls(start, end, phase, period)
            for ready, limit, lost in events:
                if next_tick(ready, phase, period) + lag + reserve < limit:
                    count += 1
                    gain += lost
        added.append(gain)
        eligible.append(count)
        volume.append(cost)
    return {
        "queries": stats(volume),
        "timelyCandidates": stats(eligible),
        "additionalCandidates": stats(added),
    }


def payload():
    need(sha(PLAN.read_bytes()) == PIN)
    stores = {mode: observations(lab.read(mode), mode) for mode in lab.PINS}
    reserve = max(v[2] for v in stores.values())
    out = {
        "traces": lab.PINS,
        "plan": PIN,
        "observedMaxToIssueMs": reserve,
        "studies": {},
    }
    for name, group in [(n, [v]) for n, v in stores.items()] + [
        ("combined", list(stores.values()))
    ]:
        out["studies"][name] = {
            "durationMs": sum(span[1] - span[0] for span, _, _ in group),
            "opportunities": sum(len(events) for _, events, _ in group),
            "bothMissed": sum(lost for _, events, _ in group for _, _, lost in events),
            "usingAllOffsets": [
                {"periodMs": p, "lagMs": lag, **assess(group, p, lag, reserve)}
                for p in PERIODS
                for lag in LATENCY
            ],
        }
    return (json.dumps(out, indent=2, sort_keys=True) + "\n").encode()


def main():
    data = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_bytes(data)
    need(OUT.read_bytes() == data)
    print("Handoff periodic checks", sha(data))


if __name__ == "__main__":
    main()

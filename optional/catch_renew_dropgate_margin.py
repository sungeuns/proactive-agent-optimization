"""Time-assignment sensitivity of DropGate DOM readings. No browser required."""

import json
import sys
from bisect import bisect_right
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "results/measured/catch-renew-dropgate.json"
PIN = "9d9ba1f7d884885ab3d6e0439547145a49d277b44e75179248fd31490a680a32"
SCORE = "9f86f3c93bbc91e6fdbd867f1d4120e238ae2b76e943a51a0c7938d6dd1c9922"
MODES = ("price", "after", "pause", "lag")
LEADS = (15, 40, 75)
SHIFTS = (0, 8, 16, 33, 75)
CONVENTIONS = ("forward", "center", "backward")


def need(ok):
    if not ok:
        raise ValueError("inconsistent DropGate margin")


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def windows(samples, stop, convention="forward", delay=0, limit=50):
    need(
        convention in CONVENTIONS
        and type(delay) is int
        and delay >= 0
        and type(limit) is int
        and limit > 0
    )
    times = [s["at"] for s in samples]
    need(times and times[-1] <= stop and all(a <= b for a, b in pairwise(times)))
    for i, t in enumerate(times):
        prev = times[i - 1] if i else t
        after = times[i + 1] if i + 1 < len(times) else stop
        if convention == "forward":
            a, b = t, min(after, t + limit)
        elif convention == "backward":
            a, b = max(prev, t - limit), t
        else:
            a = max((prev + t + 1) // 2, t - limit // 2)
            b = min(
                (t + after + 1) // 2 if i + 1 < len(times) else t, t + (limit + 1) // 2
            )
        if a < b:
            yield a + delay, b + delay, samples[i]["values"]


def evaluate(doc, convention="forward", delay=0, limit=50):
    out = {
        str(k): {
            m: Counter(
                dict.fromkeys(
                    (
                        "stable",
                        "known",
                        "right",
                        "hidden",
                        "wrong",
                        "invalid",
                        "priceError",
                        "badStates",
                    ),
                    0,
                )
            )
            for m in MODES
        }
        for k in LEADS
    }
    for run in doc["runs"]:
        indexes = [run["modes"].index(m) for m in MODES]
        frames = list(windows(run["samples"], run["stop"], convention, delay, limit))
        ends = [entry[1] for entry in frames]
        rows = run["states"][1:]
        for j, r in enumerate(rows):
            a = r["end"]
            b = rows[j + 1]["begin"] if j + 1 < len(rows) else run["stop"]
            need(a <= b)
            val = r["price"] + r["fee"]
            truth = val if r["stock"] and val <= run["cap"] else None
            group = out[str(r["lead"])]
            wrong = set()
            for counter in group.values():
                counter["stable"] += b - a
            i = bisect_right(ends, a)
            while i < len(frames) and frames[i][0] < b:
                start, end, values = frames[i]
                amount = min(b, end) - max(a, start)
                for k, m in zip(indexes, MODES, strict=True):
                    x = values[k]
                    z = group[m]
                    z["known"] += amount
                    if x is not None and x != truth:
                        z["wrong"] += amount
                        z["invalid" if truth is None else "priceError"] += amount
                        wrong.add(m)
                    elif truth is not None:
                        z["right" if x == truth else "hidden"] += amount
                i += 1
            for mode in wrong:
                group[mode]["badStates"] += 1
    return out


def onset(doc):
    # Starting from zero contradictions, find first positive integer shift
    # whose translated reading intersects a contradictory stable state.
    out = {}
    for run in doc["runs"]:
        frames = list(windows(run["samples"], run["stop"]))
        ends = [entry[1] for entry in frames]
        index = run["modes"].index("pause")
        for r in run["states"][1:]:
            t = r["end"]
            total = r["price"] + r["fee"]
            truth = total if r["stock"] and total <= run["cap"] else None
            for i in range(bisect_right(ends, t) - 1, -1, -1):
                _, end, x = frames[i]
                if x[index] is not None and x[index] != truth:
                    k = str(r["lead"])
                    out[k] = min(out.get(k, t - end + 1), t - end + 1)
                    break
    return out


def report(doc):
    result = {f"forward{d}": evaluate(doc, delay=d) for d in SHIFTS}
    for name in CONVENTIONS[1:]:
        result[name] = evaluate(doc, name)
    for cap in LEADS:
        result[f"limit{cap}"] = evaluate(doc, limit=cap)
    need(all(group["pause"]["wrong"] == 0 for group in result["forward0"].values()))
    for table in result.values():
        for group in table.values():
            for z in group.values():
                need(
                    z["known"] <= z["stable"]
                    and z["wrong"] == z["invalid"] + z["priceError"]
                )
    return {"cases": result, "onset": onset(doc)}


def digest(result):
    return sha256(
        json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def main(args):
    need(not args)
    result = report(frozen())
    need(digest(result) == SCORE)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])

"""Time repeated publication of equal, canonical public offers. No networks or live sellers."""

import hashlib
import json
import platform
import sys
import time
from itertools import permutations
from pathlib import Path
from statistics import median

from tools import offerwatch_renew_step as step

from . import catch_renew_step_data as data

check, cal = data.check, step.cal
CACHE_HASH = "747a27ffd0ef2d8a3b12bd68ec9f3791a40148acb6c0c55deaa9171e99eaf583"
PLAN_HASH = "d26e5ff9eb3f1a898dd03beba6cb037ebe64c1998fc41a849c3b5a4b59357ea1"
NAMES = ("full", "packet", "warm")
ORDERS = list(map(list, permutations(NAMES)))
KEYS = [f"{season}-{cc}" for season in ("summer", "autumn") for cc in data.cal.MARKETS]


def pins():
    check(data.cal.digest(data.PLAN) == PLAN_HASH)
    return [
        data.cal.digest(Path(f))
        for f in (
            data.PLAN,
            __file__,
            data.__file__,
            step.__file__,
            cal.__file__,
            data.cal.INPUTS,
            data.autumn.INPUTS,
        )
    ]


def inputs(rows):
    check(len(rows) == 50)
    head = (cal.HEADER + "\n").encode()
    raw = head
    frames = []
    previous = None
    for end, body in rows:
        check(body.count("\n") == 100)
        raw += body.encode()
        if previous is not None:
            frames.append((previous, raw, head + body.encode()))
        previous = end
    return frames


def export(mode, frames):
    out = [cal.pack(frames[0][1])]
    if mode == "warm":
        state = step.restore(out[0], frames[1][0])
    for prev, whole, single in frames[1:]:
        if mode == "full":
            result = cal.pack(whole)
        elif mode == "packet":
            result = step.advance(out[-1], single, previous_end_ms=prev)
        else:
            check(mode == "warm")
            state = step._next(state, single, prev)
            result = step.encode(state)
        out.append(result)
    return out


def measure():
    info = pins()
    check(data.cal.digest(data.CACHE) == CACHE_HASH)
    raw = json.loads(data.CACHE.read_bytes())
    payloads = {
        k: inputs(raw[season][cc]) for k in KEYS for season, cc in [k.split("-")]
    }
    runs = []
    digests = {}
    for order in ORDERS:
        row = {}
        for k, frames in payloads.items():
            prior = None
            times = {}
            for mode in order:
                start = time.perf_counter_ns()
                cpu = time.process_time_ns()
                outputs = export(mode, frames)
                used = time.process_time_ns() - cpu
                duration = time.perf_counter_ns() - start
                check(len(outputs) == 49 and (prior is None or prior == outputs))
                prior = outputs
                times[mode] = [duration, used]
            digest = hashlib.sha256(b"\n".join(prior)).hexdigest()
            check(digests.setdefault(k, digest) == digest)
            row[k] = times
        runs.append({"order": order, "groups": row})
        print(order, totals(row), flush=True)
    return {
        "sources": info,
        "python": platform.python_version(),
        "input": CACHE_HASH,
        "digests": digests,
        "runs": runs,
    }


def totals(row):
    return {m: [sum(r[m][i] for r in row.values()) for i in (0, 1)] for m in NAMES}


def verify(doc):
    check(doc["sources"] == pins() and doc["input"] == CACHE_HASH)
    check(
        set(doc["digests"]) == set(KEYS)
        and len(set(doc["digests"].values())) == len(KEYS)
    )
    for v in doc["digests"].values():
        check(len(v) == 64 and bytes.fromhex(v).hex() == v)
    for order, row in zip(ORDERS, doc["runs"], strict=True):
        check(order == row["order"] and set(row["groups"]) == set(KEYS))
        for v in row["groups"].values():
            check(set(v) == set(NAMES))
            for vals in v.values():
                check(len(vals) == 2 and all(type(n) is int and n > 0 for n in vals))
    times = [totals(row["groups"]) for row in doc["runs"]]
    center = {k: [median(row[k][i] for row in times) for i in (0, 1)] for k in NAMES}
    return {
        "outputs_per_pass": len(KEYS) * 49,
        "passes": len(times),
        "median_ms": {k: [round(t / 1e6, 3) for t in v] for k, v in center.items()},
        "ratios": {
            k: [round(center["full"][i] / t, 3) for i, t in enumerate(center[k])]
            for k in NAMES[1:]
        },
    }


def main(args):
    if args == ["--measure"]:
        check(not data.FILE.exists())
        doc = measure()
        verify(doc)
        with data.FILE.open("xb") as f:
            f.write(data.encode(doc) + b"\n")
    elif args == ["--replay"]:
        doc = json.loads(data.FILE.read_bytes())
        repeat = measure()
        check(doc["digests"] == repeat["digests"])
        print(verify(repeat))
    else:
        check(not args)
    print(verify(json.loads(data.FILE.read_bytes())))


if __name__ == "__main__":
    main(sys.argv[1:])

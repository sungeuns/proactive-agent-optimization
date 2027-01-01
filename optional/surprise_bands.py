"""Compare public and personal alert policies with the price timeline held fixed."""

import argparse
import hashlib
import importlib.util
import json
from bisect import bisect_right
from pathlib import Path

from pao.core import require

from . import surprise_history as base

SOURCES = {
    "2024-06": base.MONTHS["2024-06"],
    "2024-07": (31, "acdc655ffa115b65a67903e6c2d6a681cd2139caaeb4311db842eb63dc4f6580"),
}
REPORT = Path(__file__).resolve().parents[1] / "results/surprise-bands.json"
DAY = 86400
DELAY = 600
READ = 15
RETRY = 120
TARGETS = (50, 100, 150, 250, 400, 500, 750)
PUBLIC = (100, 200, 300, 500, 1000)
COMMON = ("all", "drops", "inside", "deeper", "steps", "low", "deep")
PERSONAL = ("cross", "under")
LOSSES = ("tenth", "ok", "blackout")
METHODS = (*COMMON, *PERSONAL)
COLUMNS = (
    "generated",
    "repeated",
    "not_sent",
    "lost",
    "late",
    "initial",
    "first",
    "quick",
    "day",
    "queries",
)


def archive(month):
    # Isolate the extra month so importing this script cannot change the earlier replay.
    spec = importlib.util.spec_from_file_location("price_windows", base.__file__)
    local = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(local)
    local.MONTHS.update(SOURCES)
    return local.read(month)


def cap(price, bps):
    return price * (10000 - bps) // 10000


def covered(public_open, minimum_drop, my_ceiling):
    """A common range covers a ceiling only if all acceptable prices lie inside."""
    require(type(public_open) is int and public_open > 0)
    require(type(minimum_drop) is int and 0 < minimum_drop < 10000)
    require(type(my_ceiling) is int and my_ceiling > 0)
    return my_ceiling <= cap(public_open, minimum_drop)


def signals(prices):
    groups = {key: [] for key in COMMON}
    floors = [cap(prices[0], n) for n in PUBLIC]
    low = prices[0]
    for i, p in enumerate(prices[1:], 1):
        prev = prices[i - 1]
        groups["all"].append(i)
        if p < prev:
            groups["drops"].append(i)
        if p <= floors[0]:
            groups["inside"].append(i)
            if p < prev:
                groups["deeper"].append(i)
                if any(p <= f < prev for f in floors):
                    groups["steps"].append(i)
            if p < low:
                groups["low"].append(i)
        if p <= floors[3]:
            groups["deep"].append(i)
        low = min(low, p)
    return groups


def private(prices, threshold):
    under = [i for i, p in enumerate(prices) if p <= threshold]
    crossing = [i for i in under if prices[i - 1] > threshold]
    return {"cross": crossing, "under": under}


def mask(w, repeat, loss):
    if loss == "ok":
        return [(False, False)] * len(w.times)
    if loss == "blackout":
        return [(t < 21600, t + RETRY < 21600) for t in w.times]
    require(loss == "tenth")
    return list(zip(w.lost, repeat, strict=True))


def score(w, flags, idx, start, end, threshold, row, retry):
    # Analyze the first qualifying revision separately from recovery by later messages.
    if start not in idx:
        row[2] += 1
    elif flags[start][0]:
        row[3] += 1
    elif w.times[start] + DELAY + READ >= end:
        row[4] += 1
    else:
        row[5] += 1
    stop = DAY
    begins = set()
    for i in idx:
        if w.prices[i] > threshold:
            continue
        lost, again = flags[i]
        if lost and (not retry or again):
            continue
        t = w.times[i] + DELAY + (RETRY if lost else 0)
        if t >= stop or t in begins:
            continue
        # A recovered earlier revision may arrive after a newer primary.
        begins.add(t)
        if (
            t + READ < stop
            and w.prices[bisect_right(w.times, t + READ) - 1] <= threshold
        ):
            stop = t + READ
    row[6] += int(stop < end)
    row[7] += int(stop < min(end, w.times[start] + 900))
    row[8] += int(stop < DAY)
    row[9] += sum(q < stop for q in begins)


def empty():
    return {
        "eligible": 0,
        "policies": {
            d: {
                k + s: [0] * len(COLUMNS)
                for k in METHODS
                for s in ("", "_repeat")
                if not (s and k in ("all", "drops"))
            }
            for d in LOSSES
        },
    }


def study(month):
    src, days = archive(month)
    findings = {str(t): empty() for t in TARGETS}
    volume = {k: [0, 0] for k in COMMON}
    own = {str(t): {k: [0, 0] for k in PERSONAL} for t in TARGETS}
    for d, windows in enumerate(days):
        for j, w in enumerate(windows):
            groups = signals(w.prices)
            for k, indices in groups.items():
                volume[k][0] += len(indices)
                volume[k][1] += sum(w.times[i] + RETRY < DAY for i in indices)
            lowest = min(w.prices)
            if lowest > cap(w.prices[0], TARGETS[0]):
                continue
            extra = [
                int.from_bytes(
                    hashlib.sha256(f"{month}/{d}/{j}/{t}/repeat".encode()).digest()[:4],
                    "big",
                )
                % 10
                == 0
                for t in w.times
            ]
            masks = {key: mask(w, extra, key) for key in LOSSES}
            for cut in TARGETS:
                key = str(cut)
                threshold = cap(w.prices[0], cut)
                if lowest > threshold:
                    break
                row = findings[key]
                row["eligible"] += 1
                personal = private(w.prices, threshold)
                first = personal["cross"][0]
                end = next(
                    (
                        w.times[i]
                        for i in range(first + 1, len(w.times))
                        if w.prices[i] > threshold
                    ),
                    DAY,
                )
                for k, indices in personal.items():
                    own[key][k][0] += len(indices)
                    own[key][k][1] += sum(w.times[i] + RETRY < DAY for i in indices)
                for k, indices in (groups | personal).items():
                    for loss, flags in masks.items():
                        p = row["policies"][loss]
                        score(w, flags, indices, first, end, threshold, p[k], False)
                        if k not in ("all", "drops"):
                            score(
                                w,
                                flags,
                                indices,
                                first,
                                end,
                                threshold,
                                p[k + "_repeat"],
                                True,
                            )
    for key, row in findings.items():
        for p in row["policies"].values():
            for k, (n, after) in (volume | own[key]).items():
                p[k][0] = n
                if k + "_repeat" in p:
                    p[k + "_repeat"][:2] = [n, after]
    return {"source": src, "targets_bps": findings}


def verify(data):
    require(data["columns"] == list(COLUMNS))
    old = json.loads(base.REPORT.read_bytes())
    for month, (days, sha) in SOURCES.items():
        m = data[month]
        source = m["source"]
        require(source["days"] == days and source["sha256"] == sha)
        rows = m["targets_bps"]
        require(set(rows) == {str(t) for t in TARGETS})
        prev = source["enrolled_products"] * days
        for cut in TARGETS:
            r = rows[str(cut)]
            n = r["eligible"]
            require(0 <= n <= prev)
            prev = n
            require(set(r["policies"]) == set(LOSSES))
            for loss, p in r["policies"].items():
                require(set(p) == set(empty()["policies"][loss]))
                for key, v in p.items():
                    require(
                        len(v) == len(COLUMNS)
                        and all(type(x) is int and x >= 0 for x in v)
                    )
                    require(sum(v[2:6]) == n and v[5] <= v[6] <= v[8] <= n)
                    require(v[7] <= v[6] and v[8] <= v[9] <= v[0] and v[1] <= v[0])
                    if key.endswith("_repeat"):
                        orig = p[key[:-7]]
                        require(v[0] == orig[0] and v[2:6] == orig[2:6])
                        require(all(v[i] >= orig[i] for i in (6, 7, 8)))
                        if loss == "ok":
                            require(v[2:] == orig[2:])
                    else:
                        require(v[1] == 0)
                    if loss == "ok":
                        require(v[3] == 0)
                    require(v[:2] == r["policies"]["ok"][key][:2])
                    if key.split("_")[0] in COMMON:
                        require(v[:2] == rows["50"]["policies"]["ok"][key][:2])
                require(
                    p["all"][2] == p["cross"][2] == p["under"][2] == p["drops"][2] == 0
                )
                require(p["all"][2:] == p["under"][2:])
                if covered(10000, 100, cap(10000, cut)):
                    require(p["inside"][2:] == p["all"][2:])
                    require(p["deeper"][2:] == p["drops"][2:])
                    require(p["inside_repeat"][2:] == p["under_repeat"][2:])
                    require(p["low"][2] == 0)
                if covered(10000, 500, cap(10000, cut)):
                    require(p["deep"][2:] == p["all"][2:])
                    require(p["deep_repeat"][2:] == p["under_repeat"][2:])
                if month == "2024-06" and cut in (100, 500):
                    prior = old["findings"][f"{month}_{cut // 100}"]
                    require(prior["summary"]["eligible"] == n)
                    for k, legacy in (("all", "price"), ("cross", "target")):
                        v = p[k]
                        vals = prior["policies"][f"{legacy}_{loss}_600"]
                        require([v[i] for i in (7, 6, 8, 9, 0)] == vals[:5])
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        obj = {"columns": list(COLUMNS)}
        for month in SOURCES:
            obj[month] = study(month)
            print(month, obj[month]["source"], flush=True)
        verify(obj)
        if REPORT.exists():
            require(obj == json.loads(REPORT.read_bytes()))
        else:
            with REPORT.open("x") as out:
                json.dump(obj, out, indent=2, sort_keys=True)
                out.write("\n")
    verify(json.loads(REPORT.read_bytes()))
    print("Verified", REPORT.name)

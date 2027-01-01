"""Same-minute request coalescing and shared observations on public prices."""

import json
import sys
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

from . import catch_cross as cross
from . import catch_cross_poll as poll
from .catch_cross import DAY, GRID, ROOT, SPAN, encode, require, sha

PLAN = ROOT / "research/catch-share-grid-plan.ko.md"
FILE = ROOT / "results/measured/catch-share-grid.json"
PLAN_SHA = "2b6c84c82a51b0d8ec99c85ef115435e9a38bb62ead6f533b11bd43ed65cec15"
PIN = "781c6b8a1e12687811010a14dd91a2bba855f75bfc1fd06b8e3639a666e71120"
CASES = {
    "one": (0,),
    "same": (0,) * 12,
    "each": tuple(range(12)),
    "six": tuple(range(0, 72, 6)),
    "ten": tuple(range(0, 120, 10)),
    "crowd": tuple(range(60)),
}
OFFSETS = sorted(set().union(*CASES.values()))
LAST = max(OFFSETS)
PER_DAY = DAY // GRID.step
WARMUP = 31 * DAY
STEPS = (180, 15, 3, 2, 1)
MASKS = {str(step): sum(1 << i for i in range(0, SPAN, step)) for step in STEPS}
ARMS = ("high", *MASKS)
FIELDS = ("client", "recovery", "origin", "miss", "shared_miss", "fp", "shared_fp")
COMMON = ("watches", "eligible", "registration")
CUTS = poll.CUTS


def bindings():
    code = Path(__file__).read_bytes()
    field = f'PIN = "{PIN}"'.encode()
    require(sha(PLAN.read_bytes()) == PLAN_SHA and code.count(field) == 1)
    return {
        "plan": PLAN_SHA,
        "source": poll.PIN,
        "dependencies": poll.bindings(),
        "program": sha(code.replace(field, b'PIN = ""')),
    }


def signature(rows, times, wake):
    """Retain precisely the edges relevant to this family of overlapping windows."""
    start = wake - DAY
    first = bisect_right(times, start) - 1
    last = bisect_right(times, wake + LAST + max(cross.DELAYS))
    # Keep the latest state up to the last enrollment and every change in the
    # queries. For the interval between them, only gaps and final state matter.
    left = bisect_right(times, start + LAST, first + 1, last)
    right = bisect_right(times, wake - SPAN, left, last)
    out = []
    if first >= 0:
        t, v = rows[first]
        age = start - t
        age = min(WARMUP + 1, max(WARMUP - LAST, age))
        out.append((-DAY - age, v))
    for t, v in rows[first + 1 : left]:
        out.append((t - wake, v))
    if left < right:
        if any(v is None for _, v in rows[left:right]):
            return ()
        out.append((-SPAN, rows[right - 1][1]))
    for t, v in rows[right:last]:
        out.append((t - wake, v))
    if not out:
        return ()
    initial = out[0][1] or 0
    return tuple((t, (3500 + v - initial if v is not None else None)) for t, v in out)


def stream_high(rows, wake):
    now = None
    values = []
    for t, v in rows:
        if t > wake:
            break
        now = v
        if t <= wake - SPAN:
            values = [v]
        else:
            values.append(v)
    return now, max(values)


@lru_cache(maxsize=8192)
def views(rows):
    """Projection onto minute-by-minute states. Bit zero is the left boundary."""
    times = [t for t, _ in rows]
    enrolled = 0
    data = [[], []]
    for delta in OFFSETS:
        seq = cross.enroll(rows, times, delta)
        if isinstance(seq, str):
            for branch in data:
                branch.append(None)
            continue
        enrolled |= 1 << (delta + SPAN)
        price, high = stream_high(rows, delta)
        for cut, branch in zip(CUTS, data, strict=True):
            cap = seq[0][1] - cut
            bits, affordable, *_ = poll.observations(seq, delta, cut)
            # The proxy has no user limit; a client checks its local cap.
            require(
                affordable == (price <= cap)
                and bool(bits and affordable) == (price <= cap < high)
            )
            branch.append((bits, affordable, price <= cap < high))
    return enrolled, tuple(tuple(b) for b in data)


def measure(offsets, records, registrations):
    """All bitmaps in this cell are relative to anchor minus 180 minutes."""
    candidates = [(d, records[d]) for d in offsets if records[d] is not None]
    total = len(candidates)
    anchors = sum(1 << (SPAN + d) for d in set(offsets))
    visits = sum(1 << (SPAN + d) for d in {delta for delta, _ in candidates})
    book = registrations & anchors
    checksums = [
        (bits << d, truth) for d, (bits, inside, truth) in candidates if inside
    ]
    result = [
        total,
        sum(truth for _, truth in checksums),
        book.bit_count(),
        2 * total,
        visits.bit_count(),
        (visits | book).bit_count(),
        0,
        0,
        0,
        0,
    ]
    for mask in MASKS.values():
        asked = visits
        individual = total * 2
        miss = fp = 0
        for d, (bits, inside, truth) in candidates:
            seen = bits & mask
            checks = mask
            if seen:
                first = seen & -seen
                checks = mask & ((first << 1) - 1)
            if bool(inside and seen) != truth:
                if truth:
                    miss += 1
                else:
                    fp += 1
            individual += checks.bit_count()
            asked |= checks << d
        coalesced = asked | book
        shared_miss = shared_fp = 0
        for bits, truth in checksums:
            if bool(bits & coalesced) != truth:
                if truth:
                    shared_miss += 1
                else:
                    shared_fp += 1
        result.extend(
            (
                individual,
                asked.bit_count(),
                coalesced.bit_count(),
                miss,
                shared_miss,
                fp,
                shared_fp,
            )
        )
    return result


def stream_cost(rows):
    start = GRID[0] - DAY
    end = GRID[-1] + LAST
    times = [t for t, _ in rows]
    first = bisect_right(times, start)
    return bisect_right(times, end) - first


def dense_traffic(rows, start, stop):
    """Post-hoc stress case. Every minute has one potential registration and return."""
    times = [t for t, _ in rows]
    cuts = {start, stop}
    for t in times:
        for edge in (t + DAY, t + DAY + WARMUP + 1, t - max(cross.DELAYS), t, t + SPAN):
            if start < edge < stop:
                cuts.add(edge)
    valid = []
    for a, b in pairwise(sorted(cuts)):
        if not isinstance(cross.enroll(rows, times, a), str):
            valid.append((a, b))
    intervals = []
    for a, b in sorted(valid + [(a - DAY, b - DAY) for a, b in valid]):
        if intervals and a <= intervals[-1][1]:
            intervals[-1] = (intervals[-1][0], max(b, intervals[-1][1]))
        else:
            intervals.append((a, b))
    # Between these edges, neither the prices nor the set of effective
    # amounts observed in the past 180 minutes can change.
    for a, b in intervals:
        cuts.update((a + SPAN, b + SPAN))
    demand_starts = [a for a, _ in intervals]
    counts = Counter(origin=sum(b - a for a, b in intervals), potential=stop - start)
    for a, b in pairwise(sorted(t for t in cuts if start <= t <= stop)):
        seq = cross.enroll(rows, times, a)
        if isinstance(seq, str):
            continue
        n = b - a
        counts["watches"] += n
        left = a - SPAN
        j = bisect_right(demand_starts, a) - 1
        require(j >= 0 and intervals[j][1] >= b)
        hot = demand_starts[j] <= left
        if hot:
            counts["continuous"] += n
        seq = [row for row in seq if row[0] <= a]
        hi = seq[-1][1]
        # Intersect actual sampled intervals with constant-price intervals.
        for (t, p), (u, _) in pairwise(seq):
            if u <= left:
                continue
            i = bisect_right(demand_starts, u - 1) - 1
            if i >= 0 and intervals[i][1] > max(left, t):
                hi = max(hi, p)
        for cut in CUTS:
            cap = seq[0][1] - cut
            at, current = cross.target(seq, cap, a)
            yes = at is not None and at > left
            seen = current <= cap < hi
            require(not seen or yes)
            if hot:
                require(yes == seen)
            counts["eligible_" + str(cut)] += n * yes
            counts["miss_" + str(cut)] += n * (yes and not seen)
    return counts


def collect():
    _, data = cross.group()
    require(GRID.step == 2 * SPAN and LAST < SPAN)
    require(OFFSETS[0] == 0 and PER_DAY * GRID.step == DAY)
    hist = {cut: Counter() for cut in CUTS}
    sites = data["Unleaded"]
    updates = 0
    dense = Counter()
    empty = views(())
    for sequence in sites.values():
        rows = cross.timeline(sequence, Counter())
        times = [t for t, _ in rows]
        updates += stream_cost(rows)
        dense.update(dense_traffic(rows, GRID[0], GRID.stop))
        cells = (
            [empty] * PER_DAY
            + [views(signature(rows, times, t)) for t in GRID]
            + [empty] * PER_DAY
        )
        for i in range(len(cells) - PER_DAY):
            _, entry = cells[i]
            future = cells[i + PER_DAY][0]
            for b, cut in enumerate(CUTS):
                hist[cut][(entry[b], future)] += 1
    views.cache_clear()
    duration = GRID[-1] + LAST - (GRID[0] - DAY)
    stream = {
        "sites": len(sites),
        "updates": updates,
        "duration": duration,
        "initial_and_updates": len(sites) + updates,
        "extra_60": len(sites) * (duration // 60),
        "extra_1": len(sites) * duration,
        "dense": dict(dense),
    }
    return hist, stream


def aggregate(hist):
    totals = {mode: [0] * (len(COMMON) + len(ARMS) * len(FIELDS)) for mode in CASES}
    for (entries, registrations), n in hist.items():
        records = dict(zip(OFFSETS, entries, strict=True))
        for name, offsets in CASES.items():
            current = measure(offsets, records, registrations)
            for j, x in enumerate(current):
                totals[name][j] += n * x
    studies = {}
    for name, metrics in totals.items():
        head = len(COMMON)
        row = dict(zip(COMMON, metrics[:head], strict=True))
        row["arms"] = {}
        for key in ARMS:
            arm = dict(zip(FIELDS, metrics[head : head + len(FIELDS)], strict=True))
            row["arms"][key] = arm
            head += len(FIELDS)
        studies[name] = row
    return studies


def replay():
    hist, stream = collect()
    return {
        "sources": bindings(),
        "stream": stream,
        "grids": {str(cut): aggregate(h) for cut, h in hist.items()},
    }


def audit(result):
    require(encode(result["sources"]) == encode(bindings()))
    reference = poll.read()["grids"]
    require(result["grids"].keys() == reference.keys())
    source = result["stream"]
    sites = source["sites"]
    d = source["dense"]
    require(d["potential"] == sites * (GRID.stop - GRID[0]))
    require(0 < d["continuous"] <= d["watches"] <= d["origin"] <= 2 * d["watches"])
    for amount in CUTS:
        require(
            0
            <= d["miss_" + str(amount)]
            <= d["eligible_" + str(amount)]
            <= d["watches"]
        )
        require(d["miss_" + str(amount)] <= d["watches"] - d["continuous"])
    require(sites == cross.read()["fuels"]["Unleaded"]["stats"]["sites"])
    require(source["duration"] == GRID[-1] + LAST - GRID[0] + DAY)
    require(
        0
        < source["updates"]
        < source["initial_and_updates"]
        == sites + source["updates"]
    )
    for step in (1, 60):
        require(source["extra_" + str(step)] == sites * (source["duration"] // step))
    for cut, blocks in result["grids"].items():
        target = reference[cut]["all"]
        require(blocks.keys() == CASES.keys())
        for name, b in blocks.items():
            n, yes, reg = (b[k] for k in COMMON)
            require(0 < yes <= n <= sites * len(GRID) * len(CASES[name]))
            require(0 < reg <= n)
            if name != "same":
                require(reg == n)
            require(set(b["arms"]) == set(ARMS))
            full = b["arms"]["high"]
            require(full["client"] == 2 * n and full["recovery"] == reg)
            for key, v in b["arms"].items():
                require(
                    set(v) == set(FIELDS)
                    and all(type(z) is int and z >= 0 for z in v.values())
                )
                require(v["fp"] == v["shared_fp"] == 0)
                require(0 <= v["shared_miss"] <= v["miss"] <= yes)
                require(reg <= v["recovery"] <= v["origin"] <= v["recovery"] + reg)
                require(full["origin"] <= v["origin"] <= v["client"])
                require(v["recovery"] + n <= v["client"])
                if key in ("high", "1"):
                    require(v["miss"] == 0)
                if key != "high":
                    require(3 * n <= v["client"] <= n * (2 + SPAN // int(key)))
                if name == "one":
                    expected = target["outcomes"][
                        "high" if key == "high" else "edge" + str(SPAN // int(key))
                    ]
                    require(n == target["watches"] and yes == target["eligible"])
                    require(
                        v["client"] == expected["total"] + n
                        and v["miss"] == expected["miss"]
                    )
                if name == "same":
                    scale = len(CASES[name])
                    single = blocks["one"]
                    require(
                        n == single["watches"] * scale
                        and yes == single["eligible"] * scale
                    )
                    for field in FIELDS:
                        factor = 1 if field in ("origin", "recovery") else scale
                        require(v[field] == single["arms"][key][field] * factor)
        for name, b in blocks.items():
            other = result["grids"]["0"][name]
            require(b["watches"] == other["watches"])
            require(b["arms"]["high"] == other["arms"]["high"])


def read():
    raw = FILE.read_bytes()
    require(sha(raw) == PIN)
    data = json.loads(raw)
    require(encode(data) == raw)
    audit(data)
    return data


if __name__ == "__main__":
    require(sys.argv[1:] in ([], ["--replay"]))
    data = read()
    if sys.argv[1:]:
        require(encode(replay()) == encode(data))
    for cut, blocks in data["grids"].items():
        for name, b in blocks.items():
            ref = b["arms"]["2"]
            print(
                cut,
                name,
                b["eligible"],
                ref["miss"],
                ref["shared_miss"],
                ref["origin"],
                b["arms"]["high"]["origin"],
            )

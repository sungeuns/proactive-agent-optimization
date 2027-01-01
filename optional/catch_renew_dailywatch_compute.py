"""One registered pair at a time. Compare actual local candidate-selection work."""

import itertools
import json
import platform
import sys
from collections import Counter
from statistics import median
from time import perf_counter_ns

from tools import offerwatch_renew_dailywatch as tool

from . import catch_renew_dailywatch as study
from .catch_renew_dailywatch_prices import ROOT, digest, encode, load, need

OUT = study.OUT.with_name("catch-renew-dailywatch-compute.json")
WIDTHS = (1, 8, 64, 256)
MODES = ("full", "decline", "index")
SOURCES = (
    "optional/catch_renew_dailywatch_compute.py",
    "research/catch-renew-dailywatch-compute-plan.ko.md",
    "tools/offerwatch_renew_dailywatch.py",
)


def dataset():
    samples = load()
    out = []
    for block in samples["cohorts"]:
        for row in block["pairs"]:
            cap, prices = study.amounts(row)
            windows = study.sequences(prices)
            pairs = [
                (sum(a), sum(b))
                for span in windows
                for a, b in itertools.pairwise(span)
            ]
            out.append((cap, pairs))
    return out


def entries(reference, n):
    # Widths >1 are powers of two. The permutation avoids an already sorted list.
    if n == 1:
        return [(reference * 95 // 100, 0)]
    return [
        (reference * (80 * (n - 1) + 40 * ((id_ * 53 + 3) % n)) // (100 * (n - 1)), id_)
        for id_ in range(n)
    ]


def evaluate(mode, data):
    log = []
    if mode == "full":
        for users, changes in data:
            for before, after in changes:
                matches = [u for cap, u in users if after <= cap < before]
                if matches:
                    log.append(matches)
    elif mode == "decline":
        for users, changes in data:
            for before, after in changes:
                if after < before:
                    matches = [u for cap, u in users if after <= cap < before]
                    if matches:
                        log.append(matches)
    elif mode == "index":
        for users, changes in data:
            ix = tool.Index(users)
            for before, after in changes:
                if after < before:
                    matches = ix.lower(before, after)
                    if matches:
                        log.append(matches)
    else:
        raise ValueError("Unknown strategy")
    return log


def verify(data):
    events = []
    scan = []
    for k, (users, changes) in enumerate(data):
        ix = tool.Index(users)
        for j, (before, after) in enumerate(changes):
            if after >= before:
                need(not ix.lower(before, after))
                continue
            expected = [u for cap, u in users if cap >= after and cap < before]
            actual = sorted(ix.lower(before, after))
            need(expected == actual)
            if expected:
                scan.append(expected)
                events.append([k, j, expected])
    return scan, {
        "eventDays": len(events),
        "hits": sum(map(len, scan)),
        "fingerprint": digest(encode(events)),
    }


def signature():
    return {name: digest((ROOT / name).read_bytes()) for name in SOURCES}


def outcomes(timed=False):
    raw = dataset()
    counts = Counter(
        "down" if a > b else "up" if a < b else "same" for _, seq in raw for a, b in seq
    )
    replay = {"pairs": len(raw), "movements": dict(counts), "results": {}}
    times = {}
    for n in WIDTHS:
        data = [(entries(base, n), seq) for base, seq in raw]
        check, meta = verify(data)
        replay["results"][str(n)] = {
            **meta,
            "naiveChecks": counts.total() * n,
            "onDeclineChecks": counts["down"] * n,
            "searchCalls": counts["down"] * 2,
        }
        if timed:
            ns = {k: [] for k in MODES}
            for i in range(3):
                for name in MODES[i:] + MODES[:i]:
                    started = perf_counter_ns()
                    log = evaluate(name, data)
                    elapsed = perf_counter_ns() - started
                    need([sorted(items) for items in log] == check)
                    ns[name].append(elapsed)
                    del log
            times[str(n)] = ns
            print(
                n,
                meta,
                {k: round(median(v) / 1e6, 2) for k, v in ns.items()},
                flush=True,
            )
        if n == 1:
            need(
                meta["hits"]
                == json.loads(study.OUT.read_bytes())["all"]["every1"]["opportunities"]
            )
    return replay, times


def measure():
    before = signature()
    replay, times = outcomes(True)
    need(before == signature())
    artifact = {
        "runtime": [platform.system(), platform.machine(), platform.python_version()],
        "sources": before,
        "outcomes": replay,
        "nanos": times,
    }
    with OUT.open("xb") as f:
        f.write(encode(artifact))


def verify_file():
    obj = json.loads(OUT.read_bytes())
    need(obj["sources"] == signature() and obj["outcomes"] == outcomes()[0])
    need(set(obj["nanos"]) == set(map(str, WIDTHS)))
    for n, cols in obj["nanos"].items():
        need(set(cols) == set(MODES))
        need(
            all(
                len(v) == 3 and all(type(k) is int and k > 0 for k in v)
                for v in cols.values()
            )
        )
        print(n, {k: round(median(v) / 1e6, 3) for k, v in cols.items()})


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        measure()
    elif sys.argv[1:] == ["--repeat"]:
        outcomes(True)
    else:
        need(len(sys.argv) == 1)
        verify_file()

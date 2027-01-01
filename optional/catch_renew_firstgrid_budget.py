"""Check constant request ceilings and opportunity recovery on the same watch timeline."""

import argparse
import json
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstgrid_budget_latest as latest
from . import catch_renew_firstknock_scale_replay as sim
from . import catch_renew_firstlist_cost as cost

ROOT = sim.ROOT
CPP = Path(__file__).with_suffix(".cpp")
OUT = ROOT / "results/catch-renew-firstgrid-budget.json"
SOURCES = [
    CPP,
    Path(latest.__file__),
    Path(sim.__file__),
    *(
        ROOT / f"research/catch-renew-firstgrid-budget-{k}.ko.md"
        for k in ("plan", "extension", "latest")
    ),
]
PIN = "efb8c71b707e65f674cdc1f4f5f016d37dee75c88855fc2b9694c96130a72d30"
SPLITS = (1, 64, 1024, 8192)
CAPS = latest.CAPS
RULES = ("fifo", "repair", "discard")
BASIC = ("single", "include100", "page24", "spread24", "page100", "spread100")
SIGNALS = ("headParts", "tailParts")
POINTS = ("firstShort", "firstLong", "short", "long", "shortOutside", "longOutside")
PROFILE = ("activeSum", "occupied", "peak", "p10", "p50", "p95")
SCHEDULE = (
    "calls",
    "heads",
    "parts",
    "priceCalls",
    "high",
    *POINTS,
    "clipShort",
    "clipLong",
    "fallback",
    "unread",
)
INLINE = ("calls", "high", "rows", "peakSpan", "abandoned", "pending", *POINTS)
TICKS = sim.END // 300
need = sim.need


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in SOURCES
    }


def parse(text):
    scores = {}
    current = {}
    profile = {}
    meta = None
    for line in text.splitlines():
        fields = line.split()
        kind = fields[0]
        if kind == "A":
            need(meta is None)
            meta = dict(
                zip(
                    ("ticks", "products", "price", "eligible", "state"),
                    map(int, fields[1:]),
                    strict=True,
                )
            )
        elif kind == "H":
            key = fields[1]
            need(key not in profile)
            profile[key] = dict(zip(PROFILE, map(int, fields[2:]), strict=True))
        else:
            need(kind in ("S", "F"))
            group, name, cap = fields[1:4]
            bucket = scores if kind == "S" else current
            dest = bucket.setdefault(group, {}).setdefault(name, {})
            need(cap not in dest)
            dest[cap] = dict(
                zip(
                    SCHEDULE if kind == "S" else INLINE,
                    map(int, fields[4:]),
                    strict=True,
                )
            )
    need(meta is not None)
    return {
        "metadata": meta,
        "profiles": profile,
        "comparisons": scores,
        "current": current,
    }


def compile_replay(dest):
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(CPP),
            "-o",
            str(dest),
        ],
        check=True,
        timeout=90,
    )


def slots(count):
    return [
        (1024 * a + b) % SPLITS[-1]
        for a, b in (sim.key(i) for i in range(1, count + 1))
    ]


def run(exe, path, ticks, assignment):
    stream = (" ".join(str(x) for x in (len(assignment), *assignment)) + "\n").encode()
    return parse(
        subprocess.check_output(
            [str(exe), str(path), str(ticks)], input=stream, timeout=180
        ).decode("ascii")
    )


def report(replay, distinct):
    return {
        "sources": sources(),
        "trace": sim.source.frozen()["sha256"],
        "prior": cost.PIN,
        "setup": {
            "seconds": 300,
            "caps": list(CAPS),
            "splits": list(SPLITS),
            "cost": "per check, per client, no carry",
            "equalLabels": ["complete HTML", "complete JSON-LD"],
            "scope": "modeled price discovery, excludes cart and actual notification",
        },
        **replay,
        "distinct": distinct,
    }


def build(path):
    ref = sim.source.frozen()
    need(sha256(path.read_bytes()).hexdigest() == ref["sha256"])
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "fixed"
        compile_replay(exe)
        rows = run(exe, path, TICKS, slots(ref["products"]))
    return report(rows, latest.replay(path, TICKS))


def bound(row, cap, split=1):
    need(all(type(v) is int and v >= 0 for v in row.values()))
    need(0 < row["high"] <= cap and row["calls"] <= row["high"] * TICKS * split)
    need(row["shortOutside"] <= min(row["short"], 8360))
    need(row["longOutside"] <= min(row["long"], 9649))
    need(row["shortOutside"] <= row["longOutside"] and row["short"] <= row["long"])
    need(row["short"] <= 97769 and row["long"] <= 104222)
    if "firstShort" in row:
        need(row["firstShort"] <= row["firstLong"] <= row["long"])
        need(row["firstShort"] <= row["short"])


def schedule(data):
    ref = sim.source.frozen()
    prev = cost.frozen()["model"]["300"]["pooled"]
    need(
        data["metadata"]
        == {
            "ticks": TICKS,
            "products": ref["products"],
            "price": 37929,
            "eligible": ref["kinds"]["W"],
            "state": 2393789,
        }
    )
    need(set(data["profiles"]) == set(map(str, SPLITS)) == set(data["comparisons"]))
    for group, m in data["comparisons"].items():
        split = int(group)
        p = data["profiles"][group]
        need(set(p) == set(PROFILE))
        need(
            p["activeSum"] == ref["pressure"]["reads"]
            and 0 < p["occupied"] <= split * TICKS
        )
        need(0 < p["p10"] <= p["p50"] <= p["p95"] <= p["peak"] <= ref["peakActive"])
        methods = BASIC + SIGNALS if split <= 64 else BASIC
        need(set(m) == set(methods))
        for key, results in m.items():
            need(set(results) == set(map(str, CAPS)))
            for cap in CAPS:
                row = results[str(cap)]
                bound(row, cap, split)
                need(set(row) == set(SCHEDULE))
                need(row["calls"] == row["priceCalls"] + row["heads"] + row["parts"])
                need(
                    row["clipShort"] <= row["short"] and row["clipLong"] <= row["long"]
                )
                need(row["clipShort"] <= row["clipLong"])
                if key in BASIC:
                    need(
                        row["priceCalls"] == row["calls"]
                        and row["fallback"] == row["unread"] == 0
                    )
                    need(p["occupied"] <= row["calls"] <= p["occupied"] * cap)
                    if key == "single":
                        need(row["high"] == min(p["peak"], cap))
                    if key == "include100":
                        need(row["high"] == min((p["peak"] + 99) // 100, cap))
                else:
                    need(
                        0 < row["heads"] <= TICKS * split
                        and row["calls"] >= TICKS * split
                    )
                    need(row["fallback"] == 0)
                if not key.endswith("24"):
                    need(
                        row["clipShort"] == row["short"]
                        and row["clipLong"] == row["long"]
                    )
                if (
                    key in BASIC
                    and cap * (100 if key == "include100" else 1) >= p["peak"]
                ):
                    need((row["firstShort"], row["firstLong"]) == (97769, 104222))
        for key in SIGNALS if split <= 64 else ():
            row = m[key]["100"]
            need((row["firstShort"], row["firstLong"]) == (97769, 104222))
            if split == 1:
                other = prev["headPages" if key == "headParts" else "tailPages"]
                for k, old in (
                    ("heads", "signalRequests"),
                    ("parts", "pageRequests"),
                    ("priceCalls", "priceRequests"),
                    ("calls", "requests"),
                ):
                    need(row[k] == other[old])
        if split == 1:
            need(
                m["single"]["100"]
                == m["include100"]["1"]
                | {"calls": 100 * TICKS, "priceCalls": 100 * TICKS, "high": 100}
            )


def current(data):
    need(set(data["current"]) == set(latest.STREAMS) == set(data["distinct"]))
    for stream, methods in data["current"].items():
        need(set(methods) == {r + str(w) for w in latest.SIZES for r in RULES})
        distinct = data["distinct"][stream]
        n = data["metadata"][stream]
        need(distinct["events"] == n and 0 < distinct["distinct"] <= n)
        need(0 < distinct["maxTargetRank"] <= distinct["peak"])
        need(set(distinct["scores"]) == set(map(str, latest.SIZES)))
        for size in latest.SIZES:
            counts = distinct["scores"][str(size)]
            need(set(counts["caps"]) == set(map(str, CAPS)))
            for cap in CAPS:
                filtered = counts["caps"][str(cap)]
                bound(filtered, cap)
                need(filtered["calls"] >= TICKS)
                for rule in RULES:
                    options = methods[rule + str(size)]
                    need(set(options) == set(map(str, CAPS)))
                    row = options[str(cap)]
                    need(set(row) == set(INLINE))
                    bound(row, cap)
                    need(row["calls"] >= TICKS and row["rows"] <= row["calls"] * size)
                    need(row["rows"] + row["pending"] + row["abandoned"] == n)
                    need(row["peakSpan"] >= distinct["peak"])
                    if rule == "discard":
                        need(
                            row["pending"] == 0
                            and row["firstShort"] == row["short"]
                            and row["firstLong"] == row["long"]
                        )
                        need(
                            filtered["calls"] <= row["calls"]
                            and filtered["short"] >= row["short"]
                            and filtered["long"] >= row["long"]
                        )
                        if cap == 1:
                            need(
                                filtered["short"] - row["short"]
                                == counts["gainShortOne"]
                            )
                            need(
                                filtered["long"] - row["long"] == counts["gainLongOne"]
                            )
                    else:
                        need(row["abandoned"] == 0)
                    if stream == "price" and cap * size >= 253:
                        need(
                            row["firstShort"] == 97769
                            and row["firstLong"] == 104222
                            and row["rows"] == n
                        )


def validate(data):
    need(
        data["sources"] == sources()
        and data["trace"] == sim.source.frozen()["sha256"]
        and data["prior"] == cost.PIN
    )
    need(data["setup"] == report({}, {})["setup"])
    schedule(data)
    current(data)
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return validate(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--local",
        action="store_true",
        help="Rebuild with the private local event trace and GCC.",
    )
    parser.add_argument("--trace", type=Path, default=sim.source.TRACE)
    args = parser.parse_args()
    data = frozen()
    if args.local:
        need(build(args.trace) == data)
    for k in ("single", "page24", "page100", "include100", "tailParts"):
        row = data["comparisons"]["1"][k]["1"]
        print(k, row["calls"], row["firstShort"], row["short"], row["long"])
    row = data["distinct"]["price"]["scores"]["100"]["caps"]["3"]
    print("latest100", row["calls"], row["short"], row["long"])


if __name__ == "__main__":
    main()

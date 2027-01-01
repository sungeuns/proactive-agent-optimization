"""Pinned sparse-watch HTTP/1.1 measurements. Replay explicitly on loopback."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from tools.sale_times import require, unique

from . import pricewindow_panel as panel

MONTH = "2026-11"
OUT = panel.OUT.with_name("aisle-http.json")
PIN = "e564e6f2654a80c12bd81b6161eeb3e58cdd8834c9a1a450add864e446af6b14"
SIZES = (1, 4, 16)
MODES = ("html", "json", "w14", "single", "batch", "range", "ignored", "blocks")
COSTS = ("body", "get", "head", "partial", "request", "response", "headBytes")


def total(c):
    return c["request"] + c["response"] + c["body"]


def summarize(traces):
    result = {}
    for size in SIZES:
        group = [x[str(size)] for x in traces]
        counts = {
            k: sum(g[k] for g in group) for k in ("lower", "first", "groups", "missing")
        }
        stats = {}
        for mode in MODES:
            costs = [g["costs"][mode] for g in group]
            agg = {k: sum(c[k] for c in costs) for k in COSTS}
            agg.update(
                total=total(agg),
                low=min(map(total, costs)),
                high=max(map(total, costs)),
                beatsW14=sum(
                    total(c) < total(g["costs"]["w14"])
                    for c, g in zip(costs, group, strict=True)
                ),
            )
            stats[mode] = agg
        result[str(size)] = {**counts, "costs": stats}
    return result


def cohort(catalog, days):
    stores = set(sorted({s for s, _ in catalog.values()})[:100])
    ids = {k: f"{s}-{p}" for k, (s, p) in catalog.items() if s in stores}
    candidates = [k for k in ids if k in days[15]]
    chosen = sorted(
        candidates,
        key=lambda k: hashlib.sha256(("aisle-97/" + ids[k]).encode("ascii")).digest(),
    )[:128]
    return ids, [chosen[i : i + 16] for i in range(0, 128, 16)]


def capture():
    catalog, days, _ = panel.load(MONTH)
    ids, sets = cohort(catalog, days)
    keys = sorted(ids, key=ids.get)
    raw = {
        "days": [
            [[ids[k], f"{day[k] // 100}.{day[k] % 100:02d}"] for k in keys if k in day]
            for day in days
        ],
        "sets": [[ids[k] for k in c] for c in sets],
    }
    p = subprocess.run(
        ["node", str(Path(__file__).with_suffix(".cjs"))],
        input=json.dumps(raw).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=180,
    )
    result = json.loads(p.stdout, object_pairs_hook=unique)
    for c, trace in zip(sets, result["traces"], strict=True):
        for n in SIZES:
            observed = trace[str(n)]
            hits = [
                k for d in days[16:30] for k in c[:n] if k in d and d[k] < days[15][k]
            ]
            require(
                observed["lower"] == len(hits) and observed["first"] == len(set(hits))
            )
            require(
                observed["missing"]
                == sum(k not in d for d in days[16:30] for k in c[:n])
            )
    result.update(
        month=MONTH,
        source=panel.prior.PINS[MONTH],
        catalog=len(ids),
        registered=len(set(days[15]) & ids.keys()),
        summary=summarize(result["traces"]),
    )
    initial = {k: v for k, v in result.items() if k not in ("study", "discovery")}
    require(
        hashlib.sha256(
            (json.dumps(initial, indent=2, sort_keys=True) + "\n").encode()
        ).hexdigest()
        == "86fc1110d37029a7cd8f1c444af5506990dc4f46b6a4cae1c6a275d78fcf209c"
    )
    previous = {k: v for k, v in result.items() if k != "discovery"}
    require(
        hashlib.sha256(
            (json.dumps(previous, indent=2, sort_keys=True) + "\n").encode()
        ).hexdigest()
        == "6dc26b44786b7f4d8383e0e0a06cb07ca88389b071a45c892fa8ed3e2f3d3402"
    )
    return verify(result)


def verify(data):
    require(data["source"] == panel.prior.PINS[MONTH] and data["month"] == MONTH)
    require((data["catalog"], data["registered"]) == (3844, 3547))
    daily = data["daily"]
    require([d["day"] for d in daily] == list(range(16, 30)))
    require(
        all(
            0 <= d["candidates"] <= d["observed"] <= 3844
            and d["stride"] > 0
            and d["stride"] % 64 == 0
            and d["blocks"] > 0
            for d in daily
        )
    )
    length = sum(d["stride"] for d in daily)
    traces = data["traces"]
    require(len(traces) == 8)
    for trace in traces:
        require(set(trace) == set(map(str, SIZES)))
        last = None
        for n in SIZES:
            t = trace[str(n)]
            require(
                0 <= t["first"] <= min(n, t["lower"])
                and 0 <= t["lower"] <= n * 14 - t["missing"] <= n * 14
            )
            require(1 <= t["groups"] <= n)
            if last:
                require(
                    all(
                        last[k] <= t[k] for k in ("first", "lower", "missing", "groups")
                    )
                )
            last = t
            s = t["costs"]
            require(set(s) == set(MODES))
            for mode, c in s.items():
                require(
                    set(c) == set(COSTS)
                    and all(type(v) is int and v >= 0 for v in c.values())
                )
                reads = 14 * (
                    n
                    if mode == "single"
                    else t["groups"]
                    if mode in ("range", "blocks")
                    else 1
                )
                require(
                    c["get"] == reads
                    and c["partial"] == (reads if mode == "range" else 0)
                )
                require(c["head"] == (14 if mode in ("range", "ignored") else 0))
                require((c["headBytes"] > 0) == (c["head"] > 0))
                require(0 < c["body"] and c["request"] + c["response"] > c["headBytes"])
            require(s["range"]["headBytes"] == s["ignored"]["headBytes"])
            require(
                s["range"]["body"] == length * t["groups"]
                and s["ignored"]["body"] == 64 * length
            )
            for mode in ("html", "json", "w14"):
                require(s[mode] == traces[0]["1"]["costs"][mode])
    require(data["summary"] == summarize(traces))
    study = data["study"]
    require(set(study) == {"16", "64", "256", "single", "batch"})
    for mode, item in study.items():
        require(
            len(item["totals"]) == 8 and all(len(row) == 16 for row in item["totals"])
        )
        for i in range(16):
            require(
                sum(row[i] for row in item["totals"])
                == sum(item[k][i] for k in ("body", "request", "response"))
            )
            require(112 <= item["get"][i] <= 112 * (i + 1))
        if mode.isdecimal():
            counts = item["occupancy"]
            require(sum(counts.values()) == 14 * int(mode))
            require(
                sum(int(k) * v for k, v in counts.items())
                == sum(d["observed"] for d in daily)
            )
            require(all(row == sorted(row) for row in item["totals"]))
        if mode == "64":
            require(item["published"] == sum(d["blocks"] for d in daily))
        for n in SIZES:
            if mode in ("single", "batch", "64"):
                old = data["summary"][str(n)]["costs"][
                    "blocks" if mode == "64" else mode
                ]
                for field in ("get", "body", "response"):
                    require(item[field][n - 1] == old[field])
                require(
                    item["request"][n - 1] >= old["request"]
                    if mode == "64"
                    else item["request"][n - 1] == old["request"]
                )
    fresh = data["discovery"]
    require(set(fresh) == {"all", "block", "direct", "metadata", "w14"})
    for c in fresh.values():
        require(
            set(c) == set(COSTS) and all(type(v) is int and v >= 0 for v in c.values())
        )
        require(c["get"] == 112 and not (c["head"] or c["headBytes"] or c["partial"]))
        require(min(c["request"], c["response"], c["body"]) > 0)
    return data


def check():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw, object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    for flag in ("write", "check", "replay"):
        group.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    if args.write:
        saved = capture()
        OUT.write_text(json.dumps(saved, indent=2, sort_keys=True) + "\n")
        print(hashlib.sha256(OUT.read_bytes()).hexdigest())
    else:
        saved = check()
        if args.replay:
            require(capture() == saved)
    print("daily paths", {k: total(c) for k, c in saved["discovery"].items()})
    for n, s in saved["summary"].items():
        print(
            n,
            {k: v for k, v in s.items() if k != "costs"},
            {k: v["total"] for k, v in s["costs"].items()},
        )


if __name__ == "__main__":
    main()

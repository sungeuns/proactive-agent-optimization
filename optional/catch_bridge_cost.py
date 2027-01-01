"""Observed promotion sharing, modelled requests and round-tripped JSON bodies."""

import argparse
import gzip
import hashlib
import json
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import catch_clock_retail as retail

ROOT = retail.ROOT
OUT = ROOT / "results/measured/catch-bridge-cost.json"
PLAN = ROOT / "research/catch-bridge-cost-plan.ko.md"
PIN = "07580dceb48c6237ece794f01b303a546cd21cd3046e8acc13aa32d8225a3edd"
SIZES = ("1", "20", "100", "all")
BINS = (1, 10, 20, 50, 100)


def require(ok):
    if not ok:
        raise ValueError("Invalid campaign-sharing evidence")


def source():
    require(retail.digest(retail.OUT) == PIN)
    panels = retail.validate(json.loads(retail.OUT.read_bytes()))
    original = retail.files()
    out = {}
    for cohort in ("base", "repeat"):
        for name, series in panels[cohort]["series"].items():
            files = []
            for i, (v, day, sha, size) in enumerate(series["0"]["days"]):
                if cohort == "base":
                    path = original[name][i][1]
                else:
                    path = (
                        ROOT
                        / "artifacts/clock-sample"
                        / f"{retail.LABELS[name]}-{v}.csv"
                    )
                files.append((path, day, sha, size))
            out[name] = cohort, files
    return out


def observe(path, day, sha, size):
    require(path.stat().st_size == size)
    units = retail.nativehistory.Capture()
    when, valid, audit = retail.nativehistory.h.read(path, units)
    require(audit["sha256"] == sha and str(when) == day)
    stats = Counter(days=1, filesBytes=size, blocked=audit["blocked"], valid=len(valid))
    stores = {}
    for key, offer in valid.items():
        graph = stores.setdefault(key[:2], defaultdict(list))
        if not offer.start <= when < offer.end:
            stats["outside"] += 1
            continue
        if not units[key]:
            stats["noUnit"] += 1
            continue
        stats["included"] += 1
        dates = str(offer.start), str(offer.end)
        for sku, money in units[key].items():
            amount = int(money * 10000)
            require(money * 10000 == amount and 0 < amount < 2**53)
            graph[sku].append((key[-1], dates, amount))
    stats["shops"] = len(stores)
    stats["empty"] = sum(not v for v in stores.values())
    # Capture also saw unusable offers (inactive, blocked, no readable amount).
    # Count their distinct numbers towards a whole-shop listing.
    return stats, stores, Counter(key[:2] for key in units)


def order(sku):
    return hashlib.sha256(("OfferClock-v1/" + sku).encode()).digest(), sku


def basket(graph, keys):
    result = {}
    for sku in keys:
        for campaign, dates, amount in graph[sku]:
            existing, items = result.setdefault(campaign, (dates, {}))
            require(existing == dates and sku not in items)
            items[sku] = amount
    return result


def encode(before, current, shared):
    """Enumerate offers then products in the same order in either format."""
    out = []
    for key in sorted(before.keys() | current.keys()):
        prior, left = before.get(key, (None, {}))
        dates, right = current.get(key, (None, {}))
        if prior == dates and left == right:
            continue
        if shared and not right:
            out.append([key])
            continue
        changes = []
        for sku in sorted(left.keys() | right.keys()):
            new = right.get(sku)
            if left.get(sku) == new and (shared or prior == dates):
                continue
            if shared:
                changes.append([sku, new] if new else [sku])
            elif new:
                out.append([key, sku, new, *dates])
            else:
                out.append([key, sku])
        if shared:
            out.append([key, *dates, changes] if dates != prior else [key, changes])
    return out


def restore(before, packet, shared):
    result = {k: (d, dict(items)) for k, (d, items) in before.items()}
    for row in packet:
        key = row[0]
        dates, items = result.get(key, (None, {}))
        if shared:
            if len(row) == 1:
                del result[key]
                continue
            if len(row) == 4:
                dates = tuple(row[1:3])
            for line in row[-1]:
                if len(line) == 1:
                    del items[line[0]]
                else:
                    items[line[0]] = line[1]
        else:
            if len(row) == 2:
                del items[row[1]]
            else:
                dates = tuple(row[3:])
                items[row[1]] = row[2]
        if items:
            require(dates)
            result[key] = dates, items
        else:
            del result[key]
    return result


def body(prior, board, shared):
    raw = json.dumps(encode(prior, board, shared), separators=(",", ":")).encode()
    packed = gzip.compress(raw, compresslevel=6, mtime=0)
    read = json.loads(gzip.decompress(packed))
    require(restore(prior, read, shared) == board)
    return len(raw), len(packed)


def score(graph, keys, prior, listing=None):
    board = basket(graph, keys)
    n, k = len(keys), len(board)
    e = sum(len(items) for _, items in board.values())
    p = (n + 99) // 100
    old = prior or {}
    changed = {
        key for key, (dates, _) in board.items() if key in old and old[key][0] != dates
    }
    touched = sum(len(board[key][1]) for key in changed)
    renew = len(board.keys() - old.keys()) + len(changed)
    directory = k if listing is None else listing
    require(directory >= k)
    pages = (directory + 99) // 100
    listed = p + pages
    fallback = listed + (k + 19) // 20
    ceiling = (p + k) // 10 - listed
    silent = sum(
        old[key][1].get(sku) == amt
        for key in changed
        for sku, amt in board[key][1].items()
    )
    stats = Counter(
        lists=1,
        products=n,
        pairs=e,
        offers=k,
        overlap=sum(len(graph[sku]) > 1 for sku in keys),
        pages=p,
        single=n + k,
        batch=p + k,
        cartSingle=2 * n + k,
        cartBatch=p + k + n,
        both=p + (k + 99) // 100,
        ten=int(n + k >= 10 * (p + k)),
        cold=int(not old),
        warm=int(bool(old)),
        renew=renew,
        dateChanges=len(changed),
        affected=touched,
        unchangedPrice=silent,
        directory=directory,
        listed=listed,
        listedTen=int(ceiling >= 0),
        listedFivePct=fallback,
        fallbackTen=int(10 * fallback <= p + k),
        listedCache=listed + renew if old else p + k,
        spare=max(0, ceiling),
        reuse=p + renew + int(bool(old)),
        equal=int(old == board),
        fewer=int(renew + int(bool(old)) < k),
        more=int(renew + int(bool(old)) > k),
    )
    stats["k" + next((str(b) for b in BINS if k <= b), "More")] = 1
    for key, shared in (("row", False), ("group", True)):
        raw, compressed = body({}, board, shared)
        delta, small = body(old, board, shared) if old else (raw, compressed)
        stats[key + "Full"] = raw
        stats[key + "Gzip"] = compressed
        stats[key + "Patch"] = delta
        stats[key + "PatchGzip"] = small
    stats["groupBetter"] = int(stats["groupGzip"] < stats["rowGzip"])
    stats["patchBetter"] = int(stats["groupPatchGzip"] < stats["rowPatchGzip"])
    return board, stats


def panel(files):
    summary = Counter()
    bins = {size: Counter() for size in SIZES}
    cache = {}
    for entry in files:
        stats, stores, directory = observe(*entry)
        summary.update(stats)
        follow = {}
        for store, graph in stores.items():
            if not graph:
                continue
            stable = sorted(graph, key=order)
            for size in SIZES:
                count = len(stable) if size == "all" else int(size)
                if count > len(graph):
                    continue
                slot = store, size
                follow[slot], cost = score(
                    graph, stable[:count], cache.get(slot), directory[store]
                )
                bins[size].update(cost)
        cache = follow
    return {"scope": summary, "sizes": bins}


def subprocess_panel(name):
    raw = subprocess.check_output(
        [sys.executable, "-B", "-m", "optional.catch_bridge_cost", "--panel", name],
        cwd=ROOT,
    )
    print("Validated public records", name, flush=True)
    return json.loads(raw)


def combine(blocks):
    return retail.roll(blocks)


def inputs():
    return {
        "panel": PIN,
        "plan": retail.digest(PLAN),
        "program": retail.digest(Path(__file__)),
    }


def replay():
    panels = source()
    with ThreadPoolExecutor(max_workers=3) as workers:
        data = dict(zip(panels, workers.map(subprocess_panel, panels), strict=True))
    totals = {
        k: combine([data[name] for name, (cohort, _) in panels.items() if k == cohort])
        for k in ("base", "repeat")
    }
    return {
        "sources": inputs(),
        "series": data,
        "totals": totals,
        "all": combine(totals.values()),
    }


def validate(data):
    panels = source()
    require(data["sources"] == inputs() and data["series"].keys() == panels.keys())
    for key, (cohort, files) in panels.items():
        state = data["series"][key]
        counts = Counter(state["scope"])
        require(
            counts["days"] == len(files)
            and counts["filesBytes"] == sum(v[3] for v in files)
        )
        require(
            counts["valid"] == counts["included"] + counts["outside"] + counts["noUnit"]
        )
        require(state["sizes"].keys() == set(SIZES))
        total = state["sizes"]["all"]
        require(
            total["lists"] == counts["shops"] - counts["empty"]
            and total["offers"] == counts["included"]
        )
        for size, raw in state["sizes"].items():
            if not raw:
                require(size != "all")
                continue
            r = Counter(raw)
            t, n, k, e, p = (
                r[f] for f in ("lists", "products", "offers", "pairs", "pages")
            )
            require(
                t == r["cold"] + r["warm"]
                and t == sum(r["k" + str(b)] for b in (*BINS, "More"))
            )
            require(
                0 < t <= p <= n <= e
                and t <= k <= e
                and 0 <= r["overlap"] <= min(e - n, n)
            )
            require((e == n) == (r["overlap"] == 0))
            require(r["single"] == n + k and r["batch"] == p + k and r["both"] >= p + t)
            require(
                r["directory"] >= k
                and r["listed"] >= r["both"]
                and r["listed"] <= r["listedFivePct"] <= r["listed"] + k
                and r["reuse"] <= r["listedCache"] <= r["listed"] + r["renew"]
                and 0 <= r["fallbackTen"] <= r["listedTen"] <= t
                and r["unchangedPrice"] <= r["affected"]
            )
            require(
                r["cartSingle"] == r["single"] + n and r["cartBatch"] == r["batch"] + n
            )
            require(0 <= r["ten"] <= t and 0 <= r["equal"] <= r["warm"])
            require(r["reuse"] == p + r["renew"] + r["warm"] and r["renew"] <= k)
            require(
                r["fewer"] + r["more"] <= r["warm"]
                and r["dateChanges"] <= r["renew"]
                and r["dateChanges"] <= r["affected"] <= e
            )
            require(0 <= r["groupBetter"] <= t and 0 <= r["patchBetter"] <= t)
            if size != "all":
                require(n == int(size) * t and p == t)
                if size == "100":
                    require(r["ten"] == r["k1"] + r["k10"])
                elif size == "1":
                    require(r["ten"] == 0)
                else:
                    require(r["ten"] == r["k1"])
            for kind in ("group", "row"):
                for measure in ("Full", "Patch", "Gzip", "PatchGzip"):
                    require(r[kind + measure] > 0)
    for cohort in ("base", "repeat"):
        require(
            data["totals"][cohort]
            == combine(
                [
                    data["series"][key]
                    for key, (batch, _) in panels.items()
                    if batch == cohort
                ]
            )
        )
    require(
        combine(data["totals"].values()) == data["all"]
        and data["all"]["scope"]["days"] == 102
    )
    return data


def main():
    arg = argparse.ArgumentParser()
    options = arg.add_mutually_exclusive_group()
    options.add_argument("--measure", action="store_true")
    options.add_argument("--replay", action="store_true")
    options.add_argument("--panel", help=argparse.SUPPRESS)
    args = arg.parse_args()
    if args.panel:
        print(json.dumps(panel(source()[args.panel][1])))
        return
    if args.measure:
        data = validate(replay())
        OUT.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n")
    else:
        data = validate(json.loads(OUT.read_bytes()))
        if args.replay:
            require(data == validate(replay()))
    for size, r in data["all"]["sizes"].items():
        print(
            size,
            r["lists"],
            r["ten"],
            r["single"],
            r["batch"],
            r["reuse"],
            r["rowPatchGzip"],
            r["groupPatchGzip"],
        )


if __name__ == "__main__":
    main()

"""Can successive observed retail amounts be reconciled with one unchanged price?"""

import argparse
import gzip
import json
from bisect import bisect_left
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from multiprocessing import get_context
from pathlib import Path

from . import lantern_pledge_history as history

STEM = "lantern-latch-pulse-gap-window-retail"
PLAN = history.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = history.ROOT / "results/measured" / f"{STEM}.json"
PIN = "c0070ab5f0a3b6bb022241ec38fed40f0f8b88ce4062d5c1cb9d1cce5b45dbe1"
SOURCES = history.old.src.SOURCES
CUTS = (1, 5, 10, 30, 60)
MODES = ("all", "view", "cart", "purchase")
SUMMARY = (
    "rows",
    "seconds",
    "conflict",
    "unknown",
    "tail",
    "anchors",
    "skus",
    "conflict_skus",
    "paired_skus5",
    "changed_skus5",
)
PAIR = (
    "next_conflict",
    "next_unknown",
    "same",
    "higher",
    "lower",
    "different_keys",
    "different_keys_changed",
)
EDGE = ("edge_pairs", "edge_changed", "edge_higher")


def require(ok):
    if not ok:
        raise ValueError("Inconsistent retail observation counts")


def blank():
    return {
        mode: dict.fromkeys(SUMMARY, 0)
        | {"cuts": {str(d): dict.fromkeys(PAIR + EDGE, 0) for d in CUTS}}
        for mode in MODES
    }


def product(rows, last, data):
    """One file and product. Coalesce before stratifying, including price conflicts."""
    rows.sort()
    previous = {}
    paired, changed, conflicted = set(), set(), set()
    i = 0
    while i < len(rows):
        t, _, key, price = rows[i]
        flags = 0
        missing = collision = False
        while i < len(rows) and rows[i][0] == t:
            _, mode, who, amount = rows[i]
            flags |= 1 << mode
            data[mode]["rows"] += 1
            if who != key:
                key = None
            if not amount:
                missing = True
            elif price and price != amount:
                collision = True
            else:
                price = amount
            i += 1
        value = -1 if collision else 0 if missing else price
        for mode in (0, *CHANNELS[flags]):
            m = data[mode]
            m["seconds"] += 1
            if collision:
                m["conflict"] += 1
                conflicted.add(mode)
            elif missing:
                m["unknown"] += 1
            elif t + CUTS[-1] > last:
                m["tail"] += 1
            else:
                m["anchors"] += 1
            prev = previous.get(mode)
            previous[mode] = (t, value, key)
            if prev is None:
                continue
            then, old, who = prev
            dt = t - then
            if old <= 0 or then + CUTS[-1] > last or dt > CUTS[-1]:
                continue
            limit = CUTS[bisect_left(CUTS, dt)]
            row = m["cuts"][str(limit)]
            if value <= 0:
                row["next_conflict" if collision else "next_unknown"] += 1
                continue
            row["same" if old == price else "higher" if price > old else "lower"] += 1
            if who is not None and key is not None and key != who:
                row["different_keys"] += 1
                row["different_keys_changed"] += price != old
            if dt == limit:
                row["edge_pairs"] += 1
                row["edge_changed"] += price != old
                row["edge_higher"] += price > old
            if dt <= 5:
                paired.add(mode)
                if price != old:
                    changed.add(mode)
    for modes, name in (
        (previous, "skus"),
        (paired, "paired_skus5"),
        (changed, "changed_skus5"),
        (conflicted, "conflict_skus"),
    ):
        for mode in modes:
            data[mode][name] += 1


CHANNELS = {
    flags: tuple(k for k in (1, 2, 3) if flags & (1 << k)) for flags in range(16)
}


def finish(data):
    data["all"]["rows"] = sum(data[m]["rows"] for m in MODES[1:])
    for m in data.values():
        prev = dict.fromkeys(PAIR, 0)
        for row in m["cuts"].values():
            for k in PAIR:
                row[k] += prev[k]
            row["changed"] = row["higher"] + row["lower"]
            row["pairs"] = row["same"] + row["changed"]
            row["none"] = (
                m["anchors"] - row["pairs"] - row["next_conflict"] - row["next_unknown"]
            )
            prev = row
    return data


def replay(job):
    root, key = job
    rel, pin, start, _ = SOURCES[key]
    path = root / Path(rel).name
    require(history.digest(path) == pin)
    by_product = defaultdict(list)
    start = date.fromisoformat(start)
    offsets = {
        (start + timedelta(days=i)).isoformat().encode(): i * 86400
        for i in range(-1, 200)
    }
    last = count = 0
    with gzip.open(path, "rb") as src:
        require(next(src).rstrip() == history.old.src.p.HEADER.encode())
        for raw in src:
            count += 1
            stamp, event, sku, rest = raw.split(b",", 3)
            if event not in history.TYPES:
                continue
            _, amount, user, _ = rest.rsplit(b",", 3)
            t = (
                offsets[stamp[:10]]
                + 3600 * int(stamp[11:13])
                + 60 * int(stamp[14:16])
                + int(stamp[17:19])
            )
            last = max(t, last)
            by_product[int(sku)].append(
                (
                    t,
                    history.TYPES[event] + 1,
                    int(user),
                    history.parse_price(amount) if amount else 0,
                )
            )
    data = blank()
    modes = list(data.values())
    for rows in by_product.values():
        product(rows, last, modes)
    return key, {"rows": count, "series": finish(data)}


def collect(root, workers):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, k) for k in SOURCES]))
    return {
        "plan": history.digest(PLAN),
        "credit": "REES46 cosmetics 2019-10 to 2020-02 and electronics events. Observed prices only.",
        "archives": {k: s[1] for k, s in SOURCES.items()},
        "parts": parts,
    }


def save(doc):
    with FILE.open("xb") as out:
        out.write((json.dumps(doc, sort_keys=True, indent=2) + "\n").encode())


def totals(doc, mode="all", selected=None):
    """Sum file strata. The same product observed in two months counts twice."""
    if selected is None:
        selected = tuple(SOURCES)
    require(mode in MODES and selected and len(selected) == len(set(selected)))
    result = blank()[mode]
    for name in selected:
        series = doc["parts"][name]["series"][mode]
        for k in SUMMARY:
            result[k] += series[k]
        for t, row in series["cuts"].items():
            total = result["cuts"][t]
            for k, v in row.items():
                total[k] = total.get(k, 0) + v
    return result


def verify_series(m):
    require(set(m) == {*SUMMARY, "cuts"})
    require(all(type(m[k]) is int and m[k] >= 0 for k in SUMMARY))
    require(
        m["seconds"] == sum(m[k] for k in ("conflict", "unknown", "tail", "anchors"))
    )
    require(
        m["changed_skus5"]
        <= m["paired_skus5"]
        <= m["skus"]
        <= m["seconds"]
        <= m["rows"]
    )
    require(m["conflict_skus"] <= min(m["skus"], m["conflict"]))
    require(set(m["cuts"]) == set(map(str, CUTS)))
    prev = dict.fromkeys((*PAIR, "changed", "pairs"), 0)
    for d in CUTS:
        r = m["cuts"][str(d)]
        require(set(r) == {*PAIR, *EDGE, "pairs", "changed", "none"})
        require(all(type(n) is int and n >= 0 for n in r.values()))
        require(r["changed"] == r["higher"] + r["lower"])
        require(r["pairs"] == r["same"] + r["changed"])
        require(
            r["pairs"] + r["next_conflict"] + r["next_unknown"] + r["none"]
            == m["anchors"]
        )
        require(all(prev[k] <= r[k] for k in PAIR))
        require(
            r["edge_higher"]
            <= r["edge_changed"]
            <= r["edge_pairs"]
            <= r["pairs"] - prev["pairs"]
        )
        require(r["edge_changed"] <= r["changed"] - prev["changed"])
        require(r["edge_higher"] <= r["higher"] - prev["higher"])
        require(r["different_keys_changed"] <= min(r["different_keys"], r["changed"]))
        require(r["different_keys"] - r["different_keys_changed"] <= r["same"])
        if d == 5:
            require(
                m["paired_skus5"] <= r["pairs"] and m["changed_skus5"] <= r["changed"]
            )
        prev = r


def verify(doc):
    require(doc["plan"] == history.digest(PLAN))
    require(doc["archives"] == {k: s[1] for k, s in SOURCES.items()})
    require(set(doc["parts"]) == set(SOURCES))
    prior = history.load()["parts"]
    for name, part in doc["parts"].items():
        require(part["rows"] == prior[name]["rows"])
        m = part["series"]
        require(set(m) == set(MODES))
        for series in m.values():
            verify_series(series)
        require(
            sum(m[k]["rows"] for k in MODES[1:]) == m["all"]["rows"] <= part["rows"]
        )


def read():
    require(history.digest(FILE) == PIN)
    doc = json.loads(FILE.read_bytes())
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser()
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--measure", action="store_true")
    flags.add_argument("--replay", action="store_true")
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    if args.measure or args.replay:
        if not args.archives:
            parser.error("Supply the six local pinned archives with --archives")
        if args.measure and FILE.exists():
            parser.error("Measurement already exists")
        measured = collect(args.archives, args.workers)
        verify(measured)
        if args.measure:
            save(measured)
        else:
            require(measured == read())
    doc = read()
    print(json.dumps(totals(doc), sort_keys=True))


if __name__ == "__main__":
    main()

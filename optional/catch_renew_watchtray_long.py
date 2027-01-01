"""Frozen 28/56/84-day Malaysian PriceCatcher comparison on a common calendar."""

import json
import sys
from array import array
from collections import Counter
from hashlib import sha256
from itertools import pairwise

from . import catch_renew_watchtray_ab as ab

prior = ab.prior
need = prior.need
OUT = prior.ROOT / "results/catch-renew-watchtray-long.json"
SOURCE = prior.ROOT / "results/measured/catch-renew-bank.json"
OLD = "a0be667aadc9c52d48bce5d9f4c92873e9f20470d3949427644a36ca33ff29c6"
PIN = "253c9b3117beb1bf4cdfc948b483feeafc4e9b22550bab093311c17bfb6cbf69"
DURATIONS = (28, 56, 84)
PERIODS = (7, 14)
OFFSETS = {"2025-05": 0, "2025-06": 31, "2025-07": 61}


def sources():
    raw = SOURCE.read_bytes()
    need(sha256(raw).hexdigest() == OLD)
    bank = json.loads(raw)["data"]
    sources = {}
    for q in ("2025Q2", "2025Q3"):
        for item in bank[q]["meta"]["sources"]:
            name = item["file"]
            month = name[-11:-4]
            if month in OFFSETS:
                sources[month] = {k: item[k] for k in ("file", "rows", "sha256")} | {
                    "url": "https://storage.data.gov.my/pricecatcher/" + name
                }
    need(list(sources) == list(OFFSETS))
    return sources


def read():
    products = {}
    prices = {}
    rows = [0] * 92
    used = [0] * 84
    for month, meta in sources().items():
        source = prior.ROOT / "artifacts/prices-grocery" / meta["file"]
        need(sha256(source.read_bytes()).hexdigest() == meta["sha256"])
        n = duplicates = 0
        stamp = month.encode()
        with source.open("rb") as f:
            need(next(f).strip() == b"date,premise_code,item_code,price")
            for raw in f:
                day, a, b, c = raw.strip().split(b",")
                n += 1
                need(day[:7] == stamp)
                slot = OFFSETS[month] + int(day[-2:]) - 1
                rows[slot] += 1
                if slot >= 84:
                    continue
                k = int(a), int(b)
                if min(k) <= 0:
                    continue
                if c not in prices:
                    prices[c] = prior.my.sen(c)
                if k not in products:
                    products[k] = array("i", [0]) * 84
                duplicates += prior.my.update(products[k], slot, prices[c])
                used[slot] += 1
        need(n == meta["rows"] and duplicates == 0)
        print(month, n, len(products), file=sys.stderr, flush=True)
    return products, {"rows": rows, "used": used, "items": len(products)}


def bucket():
    return {
        str(step): [
            {"counts": Counter(), "policies": {mode: Counter() for mode in ab.ARMS}}
            for _ in range(step)
        ]
        for step in PERIODS
    }


def assign(path, books):
    """Each cumulative window is scored directly with the same previous reader."""
    first = next((v for _, v, _ in path if v > 0), None)
    if first is None:
        return
    packets = None
    for pct in prior.CAPS:
        cap = first * pct // 100
        seq, _ = prior.replay(path, cap)
        if not seq:
            continue
        origin = seq[0][0]
        if packets is None:
            packets = list(ab.offered(path))
        for end in DURATIONS:
            if end <= origin:
                continue
            clip = seq[: end - origin]
            new = sum(i == episode for i, _, _, _, episode in clip[1:])
            target = books[str(pct)][str(end)]
            if end == 84 and origin < 28:
                target = books[str(pct)]["early"]
            for step in PERIODS:
                for delay, item in enumerate(target[str(step)], 1):
                    ab.case(clip, packets, cap, step, delay, new, item)


def study():
    return {
        str(pct): {key: bucket() for key in ("28", "56", "84", "early")}
        for pct in prior.CAPS
    }


def merge(books):
    for group in books.values():
        for step, phase in group["84"].items():
            early = group["early"][step]
            group["84"][step] = [
                ab.combine((x, y)) for x, y in zip(phase, early, strict=True)
            ]
    return books


def capture():
    items, audit = read()
    books = study()
    for n, series in enumerate(items.values(), 1):
        if n % 100000 == 0:
            print(n, file=sys.stderr, flush=True)
        if not any(a > v > 0 for a, v in pairwise(series)):
            continue
        assign(
            [(i * prior.DAY, max(value, 0), ()) for i, value in enumerate(series)],
            books,
        )
    return {
        "source": sources(),
        "audit": audit,
        "base": ab.PIN,
        "bank": OLD,
        "results": merge(books),
        "credit": "KPDN and DOSM Malaysia PriceCatcher, CC BY 4.0. Anonymous counts of simulated reads, opportunities and bytes. Noncommercial research.",
    }


def totals(records):
    result = ab.combine(records)
    z = result["counts"]
    a = result["policies"]
    return [
        z["paths"] // len(records),
        z["eligible"],
        z["possible"],
        a["current"]["hit"],
        a["changed"]["hit"],
        a["changed"]["duplicate"],
        a["changed"]["gap"],
        a["compressed"]["hit"],
    ]


def verify(data):
    need(data["base"] == ab.PIN and data["bank"] == OLD and data["source"] == sources())
    ab.frozen()
    audit = data["audit"]
    need(len(audit["rows"]) == 92 and len(audit["used"]) == 84)
    need(sum(audit["rows"]) == sum(z["rows"] for z in sources().values()))
    need(all(0 <= x <= y for x, y in zip(audit["used"], audit["rows"])))
    need(data["results"].keys() == study().keys())
    for windows in data["results"].values():
        need(set(windows) == {"28", "56", "84", "early"})
        for book in windows.values():
            need(set(book) == {"7", "14"})
            for label, records in book.items():
                period = int(label)
                need(len(records) == period)
                for phase in records:
                    z = phase["counts"]
                    need(
                        0 < z["paths"] <= audit["items"]
                        and z["paths"] == records[0]["counts"]["paths"]
                    )
                    need(z["eligible"] == records[0]["counts"]["eligible"])
                    need(
                        0
                        <= z["starts"]
                        <= z["possible"]
                        <= min(z["eligible"], z["reads"])
                    )
                    need(set(phase["policies"]) == set(ab.ARMS))
                    arms = {m: Counter(a) for m, a in phase["policies"].items()}
                    for m, a in arms.items():
                        need(all(type(n) is int and n >= 0 for n in a.values()))
                        need(a["late"] <= a["hit"] <= z["possible"] and a["off"] == 0)
                        need(a["hit"] + a["duplicate"] + a["gap"] <= z["reads"])
                        need(a["bytes"] >= z["reads"] * ab.HEAD.size)
                        if m != "changed":
                            need(not a["duplicate"])
                        if m not in ("current", "changed"):
                            need(not a["gap"])
                        if m in ("compressed", "raw"):
                            need(
                                a["hit"] == z["possible"]
                                and a["late"] == a["hit"] - z["starts"]
                            )
                    need(arms["current"]["bytes"] == z["reads"] * ab.HEAD.size)
                    for key in ("bytes", "hit"):
                        series = [
                            arms[m][key]
                            for m in ("barrier", "one", "two", "compressed")
                        ]
                        need(sorted(series) == series)
                combined = ab.combine(records)
                need(combined["counts"]["starts"] == records[0]["counts"]["eligible"])
            a = ab.combine(book["7"])
            b = ab.combine(book["14"])
            need(a["counts"]["reads"] == b["counts"]["reads"])
            need(a["counts"]["starts"] == b["counts"]["starts"])
            need(a["counts"]["paths"] * 2 == b["counts"]["paths"])
            for k in ab.ARMS:
                need(a["policies"][k]["bytes"] == b["policies"][k]["bytes"])
        for field in ("paths", "eligible", "reads", "possible", "starts"):
            counts = {
                w: ab.combine(book["14"])["counts"][field]
                for w, book in windows.items()
            }
            need(counts["28"] <= counts["56"] <= counts["84"])
            need(counts["28"] <= counts["early"] <= counts["84"])
            if field == "paths":
                need(counts["early"] == counts["28"])
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    data = frozen()
    if sys.argv[1:]:
        need(capture() == data)
    for cap, windows in data["results"].items():
        for w, groups in windows.items():
            for interval, records in groups.items():
                print(cap, w, interval, *totals(records))


if __name__ == "__main__":
    main()

"""Derive the local, offline comparison directly from timed browser observations."""

import argparse
import json
from pathlib import Path

from optional import fold, fold_pace
from tools.sale_times import require, unique

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs/fold.ko.html"


def projection(c, row):
    screen = row["screen"]
    prices = {
        k: f"{int(t):,}원"
        for k, price, t in c["live"]
        if int(t) <= 101000 and int(price) <= 98000
    }
    seen = {}
    for sku, value, start, end, count in screen["runs"]:
        require(prices.get(sku) == value and sku not in seen)
        require(count > 0 and 0 <= start <= end < c["end"] - c["start"])
        seen[sku] = [start, end]
    require(screen["late"] == screen["remaining"] == 0)
    ms = row["checks"][0]["at"]
    stream = row.get("stream")
    if stream:
        size = sum(part[1] for part in stream["log"])
        require(ms >= stream["log"][-1][0])
    else:
        size = row["bytes"] + 8
    key = row["id"]
    request, finish, _ = c["carts"][key]
    require(c["start"] + ms <= request <= finish)
    return {
        "id": key,
        "sizes": [row["bytes"], size, row["publicHttp"]],
        "calls": len(row["calls"]),
        "saves": len(row["saves"]),
        "eligible": len(prices),
        "cart": [request - c["start"], finish - c["start"]],
        "cells": [seen.get(item) for item in fold.ITEMS],
        "dropped": row.get("discarded", 0),
    }


def project():
    stores = [{}, {}]
    for source in (fold, fold_pace):
        require(fold.digest(source.OUT) == source.PIN)
        data = json.loads(source.OUT.read_bytes(), object_pairs_hook=unique)
        require(fold.digest(source.PLAN) == data["plan"])
        for store, doc in zip(stores, data["stores"], strict=True):
            require(set(source.CASES) == set(doc["cases"]) and doc["orders"] == 0)
            for key, c in doc["cases"].items():
                order = (
                    source.PATHS[key]
                    if source is fold_pace
                    else ["hs", "hb", "js", "jb"]
                )
                by_id = {r["id"]: r for r in c["results"]}
                require(len(by_id) == len(c["results"]) == 4)
                store[key] = {
                    "duration": c["end"] - c["start"],
                    "rows": [projection(c, by_id[k]) for k in order],
                }
    return {"stores": stores, "items": fold.ITEMS}


def build():
    template = HERE.joinpath("fold.html").read_text()
    script = HERE.joinpath("fold_ui.js").read_text()
    payload = json.dumps(project(), ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return template.replace("{{DATA}}", payload).replace("{{JS}}", script).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    body = build()
    if args.check:
        require(body == OUT.read_bytes())
    else:
        OUT.write_bytes(body)
    print("Fold · 88 screens", len(body))


if __name__ == "__main__":
    main()

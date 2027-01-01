"""Shortlist authorized shops from local, public KRW price drops. No purchases or sends."""

import argparse
import json
import time
from pathlib import Path

from .woo_list import unpack, valid_market
from .woo_watch import Invalid, classify_price, load, positive, watches

FORMAT = "ow-drop-lab/1"


def check(ok):
    if not ok:
        raise Invalid("check scope, public observations and local clock")


def keyed(documents, keyset=None):
    check(type(documents) is list and 0 < len(documents) <= 10000)
    result = {}
    for row in documents:
        check(type(row) is dict and (keyset is None or row.keys() == keyset))
        market = row.get("market")
        check(valid_market(market) and market not in result)
        result[market] = row
    return result


def snapshot(documents):
    by_store = keyed(documents)
    result = {k: unpack(v) for k, v in by_store.items()}
    check(sum(map(len, result.values())) <= 10000)
    return result


def bulletin(previous, current, history=()):
    """Publisher side. Never takes a private list or includes the old price."""
    old, new = snapshot(previous), snapshot(current)
    check(old.keys() == new.keys())
    past, present = keyed(previous), keyed(current)
    # Earlier public rows never grant access to a withdrawn price or an old SKU.
    last = {k: {} for k in old}
    times = dict.fromkeys(old, 0)
    for records in history:
        source = snapshot(records)
        check(source.keys() == old.keys())
        for market, doc in keyed(records).items():
            check(times[market] < doc["observed"] < past[market]["observed"])
            times[market] = doc["observed"]
            for key in source[market].keys() & new[market].keys():
                last[market][key] = source[market][key]
    rows = []
    for market, items in sorted(new.items()):
        a, b = past[market], present[market]
        check(a["observed"] < b["observed"])
        lower, returns = [], []
        for key, (sku, value, stock) in sorted(items.items()):
            prior = old[market].get(key)
            if stock and prior and prior[0] == sku and value < prior[1]:
                lower.append([key, sku, value])
            if prior is None and stock:
                earlier = last[market].get(key)
                if earlier and earlier[0] == sku and value < earlier[1]:
                    returns.append([key, sku, value])
        rows.append(
            {
                "market": market,
                "since": a["observed"],
                "observed": b["observed"],
                "until": b["until"],
                "lower": lower,
                "returns": returns,
            }
        )
    return {"format": FORMAT, "currency": "KRW", "shops": rows}


def validate(board):
    check(
        type(board) is dict
        and board.keys() == {"format", "currency", "shops"}
        and board["format"] == FORMAT
        and board["currency"] == "KRW"
    )
    stores = keyed(
        board["shops"], {"market", "since", "observed", "until", "lower", "returns"}
    )
    total = 0
    for shop in stores.values():
        check(
            positive(shop["since"])
            and positive(shop["observed"])
            and positive(shop["until"])
            and shop["since"] < shop["observed"] < shop["until"]
            and type(shop["lower"]) is list
            and type(shop["returns"]) is list
        )
        combined = shop["lower"] + shop["returns"]
        if not combined:
            continue
        check(all(type(r) is list and len(r) == 3 for r in combined))
        total += len(combined)
        check(total <= 10000)
        unpack(
            {
                "format": "ow-lab/1",
                "currency": "KRW",
                "market": shop["market"],
                "observed": shop["observed"],
                "until": shop["until"],
                "items": [[*r, 1] for r in combined],
            }
        )
    return stores


def shortlist(board, approved, now, max_age, budget, *, candidates_only=False):
    """One bulletin GET, then at most budget-1 shop checks, with explicit catch-up."""
    check(positive(now) and positive(max_age) and positive(budget))
    stores = validate(board)
    private = keyed(approved, {"market", "last_observed", "watches"})
    ranked = []
    total = 0
    for line, (market, entry) in enumerate(private.items(), 1):
        active = watches(entry["watches"])
        total += len(active)
        check(
            total <= 10000
            and positive(entry["last_observed"])
            and entry["last_observed"] <= now
        )
        store = stores.get(market)
        hits = 0
        if not store:
            reason = "missing"
        elif (
            not store["observed"]
            <= now
            < min(store["until"], store["observed"] + max_age)
        ):
            reason = "stale"
        elif entry["last_observed"] != store["since"]:
            reason = "gap"
        else:
            reason = "rotation"
            for group in ("lower", "returns"):
                for key, sku, p in store[group]:
                    watch = active.get(key)
                    if watch is None:
                        continue
                    if watch["sku"] != sku:
                        hits = 0
                        reason = "identity"
                        break
                    if (group == "lower" or reason != "lower") and classify_price(
                        watch, (p, True)
                    ) == "confirm_cart":
                        hits += 1
                        reason = group
                if reason == "identity":
                    break
        if not candidates_only or reason != "rotation":
            ranked.append({"line": line, "reason": reason, "possible": hits})
    priority = {"lower": 0, "returns": 1, "rotation": 3}
    ranked.sort(key=lambda r: (priority.get(r["reason"], 2), -r["possible"]))
    selected = ranked[: budget - 1]
    return {
        "purpose": "read_current_public_offers_only",
        "planned": selected,
        "used": 1 + len(selected),
        "deferred": len(ranked) - len(selected),
        "needs_full_refresh": [
            r["line"]
            for r in ranked
            if r["reason"] not in ("rotation", "lower", "returns")
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_subparsers(required=True, dest="action")
    publish = modes.add_parser("build")
    publish.add_argument("previous", type=Path)
    publish.add_argument("current", type=Path)
    publish.add_argument(
        "--prior",
        type=Path,
        action="append",
        default=[],
        help="Optional older snapshots, oldest first",
    )
    plan = modes.add_parser("plan")
    plan.add_argument("board", type=Path)
    plan.add_argument("local", type=Path)
    plan.add_argument("--at", type=int, help="Replay clock in Unix seconds")
    plan.add_argument("--max-age", type=int, required=True)
    plan.add_argument("--budget", type=int, required=True)
    plan.add_argument(
        "--candidates-only",
        action="store_true",
        help="Skip rotation, keep catch-up checks",
    )
    args = parser.parse_args()
    try:
        if args.action == "build":
            value = bulletin(
                load(args.previous),
                load(args.current),
                (load(path) for path in args.prior),
            )
        else:
            value = shortlist(
                load(args.board),
                load(args.local),
                int(time.time()) if args.at is None else args.at,
                args.max_age,
                args.budget,
                candidates_only=args.candidates_only,
            )
    except Invalid:
        parser.error("Check input format, scope, observation times and read budget.")
    print(json.dumps(value, ensure_ascii=True, separators=(",", ":")))


if __name__ == "__main__":
    main()

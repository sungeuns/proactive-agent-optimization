"""Audit the unextended product, sale deadline, guest cart and visible receipt separately."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstdesk_capture as cap
from .catch_renew_firststock import LANG

live = cap.live
need, public = live.need, live.public
OUT = cap.ROOT / "results/catch-renew-firstdesk.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "8927bd7c954920e98cf825d179cbd9fa12ab8106e4199d593f39a35e8a4191c2"


def values(ids, index, hidden):
    prices, stock, _ = live.design()[index]
    return {
        live.ROSTER[i]: [ids[i], p if stock[i] else None]
        for i, p in enumerate(prices)
        if stock[i] or not hidden
    }


def listing(record, ids, index, hidden, seen):
    start, end, codes, n, count, pages, items = record
    need(start <= end <= seen // 1000 and codes == [200] and n > 0)
    need(count == len(items) and pages == 1 and items == values(ids, index, hidden))
    return n


def cart(trace, slot, index, private):
    i, start, end, codes, n, items, ext = trace
    need(i == slot and start <= end and n > 0 and ext == [])
    need(codes == ([200] if private else [200, 200, 201, 200]))
    prices, stock, fee = live.design()[index]
    p = prices[i]
    errors = [] if stock[i] else ["woocommerce_rest_product_out_of_stock"]
    need(items == [[p, 0, fee, p + fee, errors]])
    return items[0][-2] if not errors else None


def card(item, i, reason, checked, end, stop):
    need(item["key"] == str(i) and item["nodes"] == 1 and item["reused"] is False)
    need(item["text"] == f"{LANG[reason]} · INBOX-{i} · 100,000원")
    need(checked <= item["append"] <= item["shown"] <= end and item["shown"] < stop)


def oracle(grid, mode):
    indices = {"skip": [0, 2], "price": [0]}.get(mode, [0, 1, 2])
    found = {}
    for i, total in enumerate(grid[-1]):
        if total is None or total > 100000:
            continue
        history = [grid[j][i] for j in indices]
        high = any(
            v is not None
            and v - (live.design()[j][2] - 5000 if mode == "flat" else 0) > 100000
            for j, v in zip(indices, history, strict=True)
        )
        restock = None in history and mode != "hidden"
        if high or restock:
            found[i] = ("both" if high else "restock") if restock else "discount"
    return found


def store(data):
    ids = data["ids"]
    need(len(set(ids)) == len(ids) == 8 and data["orders"] == 0)
    version = data["versions"]
    need(
        version["timezone"] == data["zone"]
        and version["wordpress"] == "7.2"
        and version["woocommerce"] == "11.4.1"
    )
    editions = data["editions"]
    grid = []
    t = 0
    need(len(editions) == 4)
    for j, rec in enumerate(editions):
        stamp = rec["stamp"]
        need(
            t // 1000
            <= stamp["at"]
            <= rec["seen"] // 1000
            <= rec["done"] // 1000
            < stamp["until"]
        )
        need(63 <= stamp["until"] - stamp["at"] <= 65)
        t = rec["done"]
        for k in ("hidden", "normal"):
            listing(rec[k], ids, j, k == "hidden", rec["seen"])
        if not j:
            need(len(rec["prime"]) == 8)
            for i, obs in enumerate(rec["prime"]):
                cart(obs, i, 0, False)
        need(len(rec["truth"]) == 8)
        grid.append(
            [
                cart(obs, i, j, not live.design()[j][1][i])
                for i, obs in enumerate(rec["truth"])
            ]
        )
    target = oracle(grid, "awake")
    need(
        target == {0: "discount", 1: "restock", 3: "both", 4: "discount", 7: "discount"}
    )
    result = {}
    order = live.MODES if data["zone"] == "UTC" else live.MODES[::-1]
    for mode, entry in zip(order, data["checks"], strict=True):
        need(
            mode == entry["mode"]
            and t
            <= entry["begin"]
            <= entry["seen"]
            <= entry["end"]
            < stamp["until"] * 1000
        )
        expected = oracle(grid, mode)
        hidden = mode == "hidden"
        reads = {"price": [0, 3], "skip": [0, 2, 3]}.get(mode, [0, 1, 2, 3])
        body = sum(editions[j]["hidden" if hidden else "normal"][3] for j in reads)
        body += listing(entry["refresh"], ids, 3, hidden, entry["seen"])
        roster = []
        for i, sku in enumerate(live.ROSTER):
            rows = []
            for j in reads:
                rec = editions[j]
                p = rec["stamp"]
                prices, stock, fee = live.design()[j]
                state = "in" if stock[i] else ("unknown" if hidden else "out")
                terms = (
                    [prices[i], 5000 if mode == "flat" else fee]
                    if stock[i]
                    else [None, None]
                )
                rows.append([len(rows) + 1, p["at"], *terms, p["until"], state])
            roster.append(public.publish(sku, rows))
        page = public.catalog_page(live.SHOP, roster)
        style = mode if mode in ("price", "html") else "proof"
        need(
            entry["style"] == style
            and len(public.text(page, style).encode()) == entry["bytes"]
        )
        counts = Counter(
            eligible=len(target),
            shown=len(expected),
            complete=0,
            false=0,
            miss=len(target) - len(expected),
            late=0,
            duplicates=0,
            productGET=len(reads) + 1,
            productBody=body,
            encodedView=entry["bytes"],
            cartGET=len(expected),
            cartBody=0,
        )
        t = entry["seen"]
        need([c["slot"] for c in entry["calls"]] == list(expected))
        for c in entry["calls"]:
            i = c["slot"]
            why = c["reason"]
            need(why == expected[i] and (why == target[i] or target[i] == "both"))
            counts["complete"] += int(why == target[i])
            need(
                t <= c["begin"] <= c["checked"]
                and c["begin"] // 1000
                <= c["trace"][1]
                <= c["trace"][2]
                <= c["checked"] // 1000
            )
            need(cart(c["trace"], i, 3, True) == 100000)
            counts["cartBody"] += c["trace"][4]
            card(
                c["card"],
                i,
                why,
                c["checked"],
                entry["end"],
                min(stamp["until"] * 1000, entry["seen"] + 2500),
            )
            t = c["card"]["shown"]
        t = entry["end"]
        result[mode] = counts
    record, at, controls = data["controls"]
    listing(record, ids, 3, False, at)
    need(t <= at)
    for (name, trace, received), key in zip(
        controls,
        ("sameAmountDifferentItem", "stale", "shipping", "over", "deadline", "out"),
        strict=True,
    ):
        need(name == key and at <= received < at + 2500)
        cart(
            trace,
            2 if name == "sameAmountDifferentItem" else 6 if name == "out" else 0,
            3,
            True,
        )
    return result


def summarize(data):
    need(data["sources"] == cap.sources() and data["browser"] == "153.0.8010.12")
    need([s["zone"] for s in data["stores"]] == ["UTC", "Asia/Seoul"])
    total = {k: Counter() for k in live.MODES}
    for s in data["stores"]:
        for k, v in store(s).items():
            total[k].update(v)
    return {
        "total": total,
        "plugin": False,
        "orders": 0,
        "negativeControls": 12,
        "witnessCarts": 64,
        "scope": "Shared native captures. Counts attribute the source reads each arm used, including one refresh. Views measured before transport. No human notifications.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw, object_pairs_hook=public.app.base.unique)


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["total"]))

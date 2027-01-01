"""Verify enrollment before edits, observed products, guest witnesses and first displays."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstdesk as baseline
from . import catch_renew_firstrelay_capture as capture

live = capture.live
relay, need = live.relay, live.need
OUT = capture.ROOT / "results/catch-renew-firstrelay.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "fabae9ea16d41f79d318fd52bdc47515798c923b69c1a8a3ad455a850d88c225"
NAMES = live.main.ROSTER


def listing(trace, j, ids, t):
    start, end, codes, n, length, pages, items = trace
    prices, stock, _ = live.design()[j]
    expected = {
        NAMES[i]: [ids[i], prices[i] if stock[i] else None]
        for i in range(8)
        if j or i != 4
    }
    need(start <= end <= t // 1000 and codes == [200] and n > 0 and pages == 1)
    need(items == expected and len(items) == length)


def cart(trace, i, j, private):
    slot, start, end, codes, n, items, ext = trace
    prices, stock, fee = live.design()[j]
    need(slot == i and start <= end and ext == [] and n > 0)
    need(codes == ([200] if private else [200, 200, 201, 200]))
    errors = [] if stock[i] else ["woocommerce_rest_product_out_of_stock"]
    need(items == [[prices[i], 0, fee, prices[i] + fee, errors]])
    return None if errors else items[0][3]


def collect(data):
    ids = data["ids"]
    need(len(ids) == len(set(ids)) == 8 and data["orders"] == 0)
    versions = data["versions"]
    need(
        versions["wordpress"] == "7.2"
        and versions["woocommerce"] == "11.4.1"
        and versions["timezone"] == data["zone"]
    )
    need(len(data["editions"]) == 4)
    last = 0
    grid = []
    for j, record in enumerate(data["editions"]):
        stamp, seen = record["stamp"], record["seen"]
        need(
            last // 1000
            <= stamp["at"]
            <= record["products"][0]
            <= seen // 1000
            < data["until"]
            <= stamp["until"]
        )
        need(seen <= record["end"] < data["until"] * 1000)
        listing(record["products"], j, ids, seen)
        need(
            record["size"][0] == record["products"][3]
            and 0 < record["size"][1] < record["size"][0]
        )
        slots = [i for i in range(8) if j or i != 4]
        rows = {}
        for i, trace in zip(slots, record["witness"], strict=True):
            need(seen // 1000 <= trace[1] <= trace[2] <= record["end"] // 1000)
            rows[i] = cart(trace, i, j, not live.design()[j][1][i])
        grid.append(rows)
        last = record["end"]
    return grid


def oracle(grid, indices):
    # No seller projection or production decision code. Use only actual witness totals.
    found = {}
    for i, t in grid[indices[-1]].items():
        if t is None or t > 100000:
            continue
        rows = [grid[k][i] for k in indices[:-1] if i in grid[k]]
        while rows and rows[0] is None:
            rows.pop(0)
        high = any(v is not None and v > 100000 for v in rows)
        out = None in rows
        if out or high:
            found[NAMES[i]] = ("both" if high else "restock") if out else "discount"
    return found


def reconstruct(data, indices):
    frames = []
    previous = {}
    for seq, j in enumerate(indices, 1):
        rec = data["editions"][j]
        now = rec["products"][-1]
        changes = sorted(
            [v[0], sku, v[1] or 0] for sku, v in now.items() if previous.get(sku) != v
        )
        frames.append([seq, rec["seen"] // 1000, live.design()[j][2], changes])
        previous = now
    return {
        "format": relay.FORMAT,
        "shop": "trial",
        "series": "winter",
        "until": data["until"],
        "from": 0,
        "to": len(frames),
        "frames": frames,
    }


def check_mode(data, grid, mode, test, t):
    need(test["mode"] == mode)
    indices = {"price": [0, 3], "skip": [0, 2, 3]}.get(mode, [0, 1, 2, 3])
    target = oracle(grid, [0, 1, 2, 3])
    expected = oracle(grid, indices)
    need(len(target) == 6 and target["INBOX-4"] == "both")
    doc = reconstruct(data, indices)
    packets = live.payloads(doc, mode)
    need([live.size(raw) for raw, _ in packets] == test["transfers"])
    history = None
    events = iter(test["ops"])
    counts = Counter(
        processes=len(test["ops"]),
        eligible=len(target),
        complete=0,
        shown=0,
        wrongCartHeld=0,
        recovered=0,
        late=0,
        duplicates=0,
        false=0,
        miss=len(target) - len(expected),
        newProduct=0,
        sourceGET=len(indices),
        sourceBody=sum(data["editions"][j]["size"][0] for j in indices),
        transfers=len(packets),
        body=sum(r[0] for r in test["transfers"]),
        gzip=sum(r[1] for r in test["transfers"]),
        freshProducts=0,
        cartGET=0,
    )
    reads = indices if mode == "awake" else [0, 3]
    for k, ((_, part), j) in enumerate(zip(packets, reads, strict=True)):
        history = relay.merge(history, part)
        event = next(events)
        need(
            event["key"] == mode
            and event["op"] == ("receive" if k else "start")
            and event["exit"] == 0
            and not event["calls"]
        )
        observed = data["editions"][j]
        need(observed["seen"] <= event["start"] <= event["end"] <= observed["end"])
        winners = oracle(grid, [i for i in indices if i <= j])
        need(
            event["result"]
            == {
                "action": "observing",
                "edition": part["to"],
                "pending": [],
                "candidates": winners,
            }
        )
        if mode == "proof":
            after = int(bool(j))
            raw = live.compression.write(history, after)
            need(
                live.compression.read(raw, relay.cut(doc, 1) if after else None)
                == history
            )
            need(len(raw) == data["packed"][k])
    need(history == doc)

    def review(code=0):
        nonlocal t
        event = next(events)
        need(event["key"] == mode and event["op"] == "review" and event["exit"] == code)
        need(t <= event["start"] <= event["end"] < data["until"] * 1000)
        if code:
            need("result" not in event)
        t = event["end"]
        return event

    def verify_pair(event, slot):
        first, second = event["calls"][:2]
        need(first["op"] == "products" and second["op"] == "cart")
        need(
            event["start"]
            <= first["start"]
            <= first["end"]
            <= second["start"]
            <= second["end"]
            <= event["end"]
        )
        listing(first["trace"], 3, data["ids"], first["end"])
        need(
            first["start"] // 1000 <= first["trace"][0]
            and second["start"] // 1000
            <= second["trace"][1]
            <= second["trace"][2]
            <= second["end"] // 1000
        )
        need(cart(second["trace"], slot, 3, True) == 100000)
        counts.update(
            freshProducts=1,
            cartGET=1,
            freshBody=first["trace"][3],
            cartBody=second["trace"][4],
        )
        return first["end"], second["end"]

    for sku in sorted(expected):
        i = NAMES.index(sku)
        why = expected[sku]
        need(sku in target and (target[sku] == why or target[sku] == "both"))
        if mode == "proof" and i == 0:
            wrong = review(2)
            need(len(wrong["calls"]) == 2)
            verify_pair(wrong, 2)
            counts["wrongCartHeld"] += 1
        lost = mode == "proof" and i == 4
        event = review(-9 if lost else 0)
        need(len(event["calls"]) == 3)
        seen, checked = verify_pair(event, i)
        show = event["calls"][2]
        need(show["op"] == "show" and show["reason"] == why)
        need(
            checked
            <= show["start"]
            <= show["before"]
            <= min(data["until"] * 1000, event["calls"][1]["start"] + 2500)
            and seen <= show["before"] - 2500
            and show["card"]["shown"] < seen + 2500
        )
        baseline.card(show["card"], i, why, show["start"], event["end"], show["before"])
        receipt = {"sku": sku, "total": 100000, "reason": why}
        if lost:
            event = review()
            (call,) = event["calls"]
            need(
                call["op"] == "lookup"
                and event["start"] <= call["start"] <= event["end"]
            )
            need(
                call["receipt"]
                == receipt | {"seq": 4, "shown_ms": show["card"]["shown"]}
            )
            counts["recovered"] += 1
        need(event["result"] == receipt | {"action": "done"})
        counts.update(shown=1, complete=int(why == target[sku]), newProduct=int(i == 4))
    for status in ["observing", "observing"] + (["done"] if mode == "proof" else []):
        event = review()
        need(not event["calls"] and event["result"] == {"action": status})
    need(next(events, None) is None)
    return counts, t


def summarize(data):
    need(data["sources"] == capture.sources() and data["browser"] == "153.0.8010.12")
    need([s["zone"] for s in data["stores"]] == ["UTC", "Asia/Seoul"])
    total = {m: Counter() for m in live.MODES}
    packed = 0
    for s in data["stores"]:
        grid = collect(s)
        t = s["editions"][-1]["end"]
        order = live.MODES if s["zone"] == "UTC" else live.MODES[::-1]
        for mode, test in zip(order, s["checks"], strict=True):
            stats, t = check_mode(s, grid, mode, test, t)
            total[mode].update(stats)
        need(len(s["packed"]) == 2)
        packed += sum(s["packed"])
    return {
        "total": total,
        "packedGzip": packed,
        "witnessCarts": 62,
        "orders": 0,
        "scope": "Two local WooCommerce stores. Shared observations, distinct CLI processes. Host remained running. Gzip sizes are body measurements. No push or human receipt.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return relay.decode(raw)


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["total"]))

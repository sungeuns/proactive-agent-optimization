"""Independently reconcile private cart witnesses, shipping-aware evidence and real cards."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstbasket_capture as cap
from .catch_renew_firststock import LANG

live = cap.live
need, book = live.need, live.relay
OUT = cap.ROOT / "results/catch-renew-firstbasket.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "ad740c07e4af547414212b945ca1f3bb701dc277eaefe826119f24b3b8a17d3e"


def catalog(trace, ids, prices, stock, t):
    a, b, codes, size, n, pages, items = trace
    need(
        a <= b <= t // 1000
        and size > 0
        and codes == [200]
        and n == len(ids)
        and pages == 1
    )
    need(
        items
        == {
            f"INBOX-{i}": [key, prices[i] if stock[i] else None]
            for i, key in enumerate(ids)
        }
    )


def witness(trace, i, slots, prices, stock, fee, threshold, prime):
    key, a, b, codes, size, items, totals, method = trace
    need(i == key and a <= b and size > 0)
    need(codes == ([200, 200] + [201] * len(slots) + [200] if prime else [200]))
    need(items == [[j, 1, prices[j], prices[j]] for j in slots])
    subtotal = sum(prices[j] for j in slots)
    free = subtotal >= threshold
    shipping = 0 if free else fee
    errors = (
        []
        if all(stock[j] for j in slots)
        else ["woocommerce_rest_product_out_of_stock"]
    )
    need(method == ("free_shipping" if free else "flat_rate"))
    need(totals == [subtotal, 0, shipping, subtotal + shipping, errors])
    return None if errors else totals[3]


def observe(data):
    need(len(data["editions"]) == 4 and data["orders"] == 0)
    need(len(data["ids"]) == len(set(data["ids"])) == 10)
    ver = data["versions"]
    need(
        ver["timezone"] == data["zone"]
        and ver["wordpress"] == "7.2"
        and ver["woocommerce"] == "11.4.1"
    )
    last = 0
    grid = []
    for j, rec in enumerate(data["editions"]):
        prices, stock, fee = live.design()[j]
        need(
            last // 1000
            <= rec["stamp"]["at"]
            <= rec["listing"][0]
            <= rec["seen"] // 1000
            <= rec["end"] // 1000
            < data["until"]
            <= rec["stamp"]["until"]
        )
        catalog(rec["listing"], data["ids"], prices, stock, rec["seen"])
        row = []
        for i, (trace, slots) in enumerate(
            zip(rec["witness"], live.SELECTED, strict=True)
        ):
            need(rec["seen"] // 1000 <= trace[1] <= trace[2] <= rec["end"] // 1000)
            row.append(witness(trace, i, slots, prices, stock, fee, 110000, j == 0))
        grid.append(row)
        last = rec["end"]
    need([r[0] for r in grid] == [110000, 114999, None, 110000])
    return grid


def card(show, i, why, total, end, until, started):
    card = show["card"]
    need(show["op"] == "show" and show["reason"] == why)
    need(card["key"] == str(i) and not card["reused"] and card["nodes"] == 1)
    expected = f"{LANG[why]} · {' + '.join(live.skus(i))} · {total:,}원"
    need(card["text"] == expected)
    need(show["start"] <= card["append"] <= card["shown"] <= end)
    need(card["shown"] < show["before"] <= min(until * 1000, started + 2500))
    return card["shown"]


def oracle(grid, indices, flat):
    result = {}
    for i, limit in enumerate(live.LIMITS):
        if grid[-1][i] is None or grid[-1][i] > limit:
            continue
        out = high = False
        for j in indices[:-1]:
            value = grid[j][i]
            if value is None:
                out = True
                continue
            if (
                flat
                and j == 2
                and sum(live.design()[j][0][item] for item in live.SELECTED[i]) < 110000
            ):
                value -= 1
            high |= value > limit
        if high or out:
            result[i] = ("both" if out else "discount") if high else "restock"
    return result


def board(data, indices, flat):
    before = {}
    frames = []
    for seq, j in enumerate(indices, 1):
        rec = data["editions"][j]
        all_items = rec["listing"][-1]
        edits = sorted(
            [key, name, p or 0]
            for name, (key, p) in all_items.items()
            if [key, p] != before.get(name)
        )
        frames.append(
            [
                seq,
                rec["seen"] // 1000,
                5000 if flat else live.design()[j][2],
                110000,
                edits,
            ]
        )
        before = all_items
    return {
        "format": book.FORMAT,
        "shop": "trial",
        "series": "winter",
        "until": data["until"],
        "from": 0,
        "to": len(frames),
        "frames": frames,
    }


def state(event, op, key, j, record, want):
    need(
        event["key"] == key
        and event["op"] == op
        and event["exit"] == 0
        and not event["calls"]
    )
    need(
        event["result"] == want
        and record["seen" if j == 0 else "when"]
        <= event["start"]
        <= event["end"]
        <= record["end"]
    )


def result(i, n, reason):
    row = {"action": "observing", "edition": n, "state": "in"}
    if reason:
        slots = live.SELECTED[i]
        subtotal = sum(live.design()[-1][0][k] for k in slots)
        fee = 0 if subtotal >= 110000 else 5000
        row.update(
            action="check_cart",
            reason=reason,
            subtotal=subtotal,
            shipping=fee,
            total=subtotal + fee,
        )
    return row


def reviewed(data, event, key, code, last):
    need(event["key"] == key and event["exit"] == code and event["op"] == "review")
    need(last <= event["start"] <= event["end"] < data["until"] * 1000)
    if code:
        need("result" not in event)
    return event["end"]


def confirmation(data, event, i, why, threshold=110000):
    calls = event["calls"]
    need(len(calls) == (3 if why else 2))
    p, c = calls[:2]
    need(p["op"] == "products" and c["op"] == "cart")
    need(
        event["start"]
        <= p["start"]
        <= p["end"]
        <= c["start"]
        <= c["end"]
        <= event["end"]
    )
    need(
        p["start"] // 1000 <= p["trace"][0]
        and c["start"] // 1000 <= c["trace"][1] <= c["trace"][2] <= c["end"] // 1000
    )
    prices, stock, fee = live.design()[-1]
    catalog(p["trace"], data["ids"], prices, stock, p["end"])
    total = witness(
        c["trace"], i, live.SELECTED[i], prices, stock, fee, threshold, False
    )
    if not why:
        return total, None
    show = calls[2]
    need(
        c["end"] <= show["start"]
        and event["start"] <= show["checkStart"] == show["before"] - 2500 <= p["start"]
    )
    return total, card(show, i, why, total, event["end"], data["until"], p["start"])


def group(data, entry, mode, grid, t):
    need(entry["mode"] == mode)
    indices = {"price": [0, 3], "skip": [0, 2, 3]}.get(mode, [0, 1, 2, 3])
    target = oracle(grid, [0, 1, 2, 3], False)
    expected = oracle(grid, indices, mode == "flat")
    need(
        target == {0: "both", 1: "discount", 2: "discount", 3: "discount", 4: "restock"}
    )
    doc = board(data, indices, mode == "flat")
    counts = Counter(
        eligible=len(target),
        shown=0,
        complete=0,
        miss=len(target) - len(expected),
        late=0,
        duplicates=0,
        false=0,
        wrongHeld=0,
        recovered=0,
        processes=len(entry["ops"]),
    )
    events = iter(entry["ops"])
    need(len(entry["transfers"]) == 2)
    saved = None
    for j, seq in ((0, 1), (3, len(indices))):
        raw, packet = live.payload(book.cut(doc, seq), mode)
        sizes = live.sizes(raw)
        need(entry["transfers"][int(bool(j))] == sizes)
        counts.update(publicBody=sizes[0], publicGzip=sizes[1])
        saved = book.merge(saved, packet) if j else packet
        for i in range(6):
            state(
                next(events),
                "receive" if j else "start",
                mode + str(i),
                0,
                data["editions"][j],
                result(i, seq, expected.get(i) if j else None),
            )
    need(doc == saved)
    for i in range(6):
        key = mode + str(i)
        why = expected.get(i)
        if not why:
            event = next(events)
            t = reviewed(data, event, key, 0, t)
            need(
                not event["calls"] and event["result"] == result(i, len(indices), None)
            )
            continue
        fault = mode == "proof" and i == 0
        if fault:
            wrong = next(events)
            t = reviewed(data, wrong, key, 2, t)
            need(confirmation(data, wrong, 5, None) == (grid[-1][i], None))
            counts["wrongHeld"] += 1
        event = next(events)
        t = reviewed(data, event, key, -9 if fault else 0, t)
        total, shown = confirmation(data, event, i, why)
        need(total == grid[-1][i] and (why == target[i] or target[i] == "both"))
        counts.update(shown=1, complete=int(why == target[i]), productGET=1, cartGET=1)
        if fault:
            event = next(events)
            t = reviewed(data, event, key, 0, t)
            (call,) = event["calls"]
            need(
                call["op"] == "lookup"
                and event["start"] <= call["start"] <= event["end"]
            )
            need(
                call["receipt"]
                == {
                    "skus": live.skus(i),
                    "seq": len(indices),
                    "reason": why,
                    "total": total,
                    "shown_ms": shown,
                }
            )
            counts["recovered"] += 1
        need(event["result"] == {"action": "done", "total": total, "reason": why})
        if fault:
            repeat = next(events)
            t = reviewed(data, repeat, key, 0, t)
            need(not repeat["calls"] and repeat["result"] == {"action": "done"})
    need(next(events, None) is None)
    return counts, t


def study(data):
    grid = observe(data)
    initial, withdraw, receive, quiet = data["cancel"]
    state(initial, "start", "cancel", 0, data["editions"][0], result(0, 1, None))
    state(withdraw, "cancel", "cancel", 0, data["editions"][0], {"action": "cancelled"})
    state(
        receive, "receive", "cancel", 0, data["editions"][-1], {"action": "cancelled"}
    )
    t = reviewed(data, quiet, "cancel", 0, data["editions"][-1]["end"])
    need(not quiet["calls"] and quiet["result"] == {"action": "cancelled"})
    order = live.MODES if data["zone"] == "UTC" else live.MODES[::-1]
    summary = {}
    for mode, entry in zip(order, data["checks"], strict=True):
        summary[mode], t = group(data, entry, mode, grid, t)
    initial, received, early, late = data["race"]
    state(initial, "start", "race", 0, data["editions"][0], result(0, 1, None))
    state(received, "receive", "race", 0, data["editions"][-1], result(0, 4, "both"))
    t = reviewed(data, early, "race", 2, t)
    need(confirmation(data, early, 0, None, 110001) == (115000, None))
    t = reviewed(data, late, "race", 0, t)
    need(confirmation(data, late, 0, "both")[0] == 110000)
    need(data["post"][1] >= t // 1000)
    need(
        witness(data["post"], 0, live.SELECTED[0], *live.design()[-1], 110001, False)
        == 115000
    )
    return summary


def summarize(data):
    need(data["sources"] == cap.sources() and data["browser"] == "153.0.8010.12")
    need([s["zone"] for s in data["stores"]] == ["UTC", "Asia/Seoul"])
    total = {mode: Counter() for mode in live.MODES}
    for s in data["stores"]:
        for mode, v in study(s).items():
            total[mode].update(v)
    return {
        "total": total,
        "controls": {"cancelled": 2, "heldBeforeCart": 2, "staleAfterCart": 2},
        "orders": 0,
        "witnessCarts": 48,
        "scope": "Two isolated shops. Public body sizes per shared subscription. Cart counts exclude separate fault injections. Screen host alive. No external delivery.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return book.decode(raw)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))

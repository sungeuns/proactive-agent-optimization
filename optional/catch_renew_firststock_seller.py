"""Audit 128 live catalog editions, carts and local agent decisions on every pair."""

import json
from collections import Counter
from hashlib import sha256

from tools import offerwatch_renew_firststock_public as agent

from . import catch_renew_firstfleet_seller as previous
from .catch_renew_firststock_seller_cases import RETURNS, ROOT, ROUNDS, inputs, sources

OUT = ROOT / "results/catch-renew-firststock-seller.json"
RAW = OUT.parent / "measured" / OUT.name
SHA = "6e74d430568edfe4247b72f548b5cf930de6ccde3f2b695272cf2142f200a2b3"
LIMIT = 100000
OOS = ["woocommerce_rest_product_out_of_stock"]


def need(condition):
    if not condition:
        raise ValueError("Mismatched FirstStock seller observations")


def encode(doc):
    return json.dumps(
        doc, separators=(",", ":"), sort_keys=True, allow_nan=False
    ).encode()


def same(doc, expected):
    need(encode(doc) == encode(expected))


def frozen():
    data = RAW.read_bytes()
    need(sha256(data).hexdigest() == SHA)
    return json.loads(data)


def confirm(rows, prior, values, until_limit=900):
    seq = len(prior[0]) + 1
    at, until = rows[0][1], rows[0][-1]
    need(type(at) is int and type(until) is int and 0 < at < until <= at + until_limit)
    need(seq == 1 or prior[0][-1][1] <= at)
    for i, (log, row, state) in enumerate(
        zip(prior, rows, values["stock"], strict=True)
    ):
        pair = [values["prices"][i], values["fee"]] if state else [None, None]
        same(row, [seq, at, *pair, until])
        log.append([*row, "in" if state else "out" if state is False else "unknown"])


def public(slot, rows):
    events = []
    for row in rows:
        state = row[5]
        key = [state, sum(row[2:4]) if state == "in" else None]
        if not events or key != events[-1][1:]:
            events.append([row[0], *key])
    return {
        "sku": f"INBOX-{slot}",
        "currency": "KRW",
        "now": rows[-1][:5],
        "stock": rows[-1][5],
        "events": events,
    }


def products(trace, values):
    status, size, rows = trace
    need(status == 200 and type(size) is int and size > 0)
    same(
        rows,
        [
            [price, stock is not False]
            for price, stock in zip(values["prices"], values["stock"], strict=True)
        ],
    )
    return size


def cart(trace, op, i, price, fee, evidence, state=True, late=False):
    slot, begin, end, codes, size, lines, extension = trace
    need(all(type(v) is int and v > 0 for v in (begin, end, size)) and begin <= end)
    same(slot, i)
    discount = 3000 if i >= 10 else 0
    expected = (
        [200] if op == "return" else [200, 200, 201, *([200] if discount else []), 200]
    )
    same(codes, expected)
    same(
        lines,
        [[price, discount, fee, price + fee - discount, OOS if state is False else []]],
    )
    if late:
        need(begin >= evidence[4])
    if evidence and not late:
        need(state is True and evidence[1] <= begin <= end < evidence[4])
        same(evidence[2:4], [price, fee])
        same(extension, previous.extension(i, evidence))
    else:
        same(extension, [])


def candidate(high, out):
    return ("both" if out else "discount") if high else ("restock" if out else None)


def replay(counts, rows, evidence):
    # The oracle scans real available prices only. Unknown and out have no amount.
    now = rows[-1]
    stamp = now[1] * 1000
    can = now[5] == "in" and sum(now[2:4]) <= LIMIT
    for j, anchor in enumerate(rows[:-1]):
        past = rows[j:-1]
        high = can and any(row[5] == "in" and sum(row[2:4]) > LIMIT for row in past)
        out = can and any(row[5] == "out" for row in past)
        truth = candidate(high, out)
        seen = can and anchor[5] == "in" and sum(anchor[2:4]) > LIMIT
        back = can and anchor[5] == "out"
        need(agent.decide(evidence["proof"], anchor, LIMIT, "either", stamp) == truth)
        join = (
            agent.decide(evidence["join"], anchor, LIMIT, "either", stamp)
            if can
            else None
        )
        need(join == candidate(high, back))
        counts["pairs"] += 1
        counts[truth or "quiet"] += 1
        if truth:
            for mode, value in (("endpoints", candidate(seen, back)), ("join", join)):
                k = "exact" if value == truth else "partial" if value else "miss"
                counts[mode + k.capitalize()] += 1
            counts["proofExact"] += 1
        else:
            need(not seen and not back and not join)


def compare_page(items, logs, counts, decisions):
    page = agent.catalog_page("trial", items)
    parsed = {}
    for mode in ("html", "json", "proof", "join"):
        data = agent.text(page, mode)
        counts[mode + "Bytes"] += len(data.encode())
        shop, edition, values = agent.parse(data, mode)
        need(shop == "trial" and edition == page["edition"])
        parsed[mode] = values
    same(parsed["html"], parsed["json"])
    same(parsed["json"], parsed["proof"])
    for i, log in enumerate(logs):
        sku = f"INBOX-{i}"
        need((sku in parsed["join"]) == (log[-1][5] == "in"))
        replay(decisions, log, {k: parsed[k].get(sku) for k in ("proof", "join")})


def campaign(data, new):
    need(data["empty"] == [] and data["orders"] == [0])
    need(data["versions"]["timezone"] == "Asia/Seoul")
    counts = Counter()
    decisions = Counter()
    logs = [[] for _ in range(10)]
    for t, step in enumerate(data["steps"], 1):
        d = inputs(t)
        stock = d["stock"]
        prices = d["prices"]
        fee = d["fee"]
        counts["editions"] += 1
        counts["available"] += sum(stock)
        counts["productsBytes"] += products(step["products"], d)
        rows = step["commit"]
        if new or all(stock):
            confirm(rows, logs, d)
            counts["commits"] += 1
            counts["freshRows"] += sum(stock)
        else:
            same(rows, [])
        expected = []
        live = {}
        for i, log in enumerate(logs):
            now = log[-1]
            if new:
                expected.append(public(i, log))
            if stock[i] and now[2:4] == [prices[i], fee]:
                live[i] = now[:5]
                if not new:
                    expected.append(previous.public(i, [r[:5] for r in log]))
        same(step["export"], expected)
        counts["recheckedRows"] += len(live)
        counts["exportBytes"] += len(encode(expected))
        if new:
            compare_page(step["export"], logs, counts, decisions)
        for op, active in (
            ("prime", t == 1),
            ("return", t in RETURNS),
            ("fresh", t == ROUNDS),
        ):
            need(active == (op in step))
            if active:
                need(len(step[op]) == 10)
                for i, trace in enumerate(step[op]):
                    cart(trace, op, i, prices[i], fee, live.get(i), stock[i])
                    counts["carts"] += 1
                    if op == "return":
                        counts["outCarts"] += int(not stock[i])
                        counts["openCarts"] += int(stock[i])
                        counts["approved"] += int(i in live)
    need(counts["editions"] == ROUNDS)
    if new:
        same(data["next"], [])
        same(data["after"], data["steps"][-1]["export"])
    else:
        confirm(data["next"], logs, inputs(ROUNDS))
        same(
            data["after"],
            [previous.public(i, [r[:5] for r in log]) for i, log in enumerate(logs)],
        )
    return counts, decisions


def controls(data):
    need(data["versions"]["timezone"] == "UTC" and data["orders"] == [0])
    logs = [[] for _ in range(3)]
    normal = [True] * 3
    withheld = [None, False, True]

    def confirm_point(rows, states, ttl=900):
        confirm(rows, logs, {"prices": [95000] * 3, "fee": 5000, "stock": states}, ttl)

    confirm_point(data["start"], normal)
    for i, trace in enumerate(data["prime"]):
        cart(trace, "prime", i, 95000, 5000, logs[i][-1][:5])
    need(len(data["prime"]) == 3)
    confirm_point(data["withheld"], withheld)
    products(data["products"], {"prices": [95000] * 3, "stock": withheld})
    for name, states in (("masked", withheld), ("ready", normal)):
        if name == "ready":
            confirm_point(data["restored"], states)
        point = data[name]
        same(point["export"], [public(i, log) for i, log in enumerate(logs)])
        page = agent.catalog_page("trial", point["export"])
        parsed = agent.parse(agent.text(page, "proof"), "proof")[2]
        for i, (log, trace, state) in enumerate(
            zip(logs, point["carts"], states, strict=True)
        ):
            cart(trace, "return", i, 95000, 5000, log[-1][:5] if state else None, state)
            verdict = agent.decide(
                parsed[f"INBOX-{i}"], log[0], LIMIT, "either", log[-1][1] * 1000
            )
            same(verdict, "restock" if name == "ready" and i == 1 else None)
    cart(data["after"], "return", 2, 95000, 5000, None)
    cart(data["coupon"], "prime", 12, 95000, 5000, None)
    for kind in ("price", "stock", "profile"):
        point = data[kind]
        same(point["export"], [])
        need(len(point["carts"]) == 3)
        for i, trace in enumerate(point["carts"]):
            price = 94500 if kind == "price" and i == 0 else 95000
            fee = 5500 if kind == "price" else 5000
            state = kind != "stock" or i != 0
            proof = logs[i][-1][:5] if kind == "stock" and i else None
            cart(trace, "return", i, price, fee, proof, state)
        confirm_point(point["restore"], normal)
    same(data["zero"], [])
    confirm_point(data["short"], normal, 3)
    same(data["late"]["export"], [])
    need(len(data["late"]["carts"]) == 3)
    for i, trace in enumerate(data["late"]["carts"]):
        cart(trace, "return", i, 95000, 5000, logs[i][-1][:5], late=True)
    return {
        "carts": 3 + 6 + 2 + 9 + 3,
        "unknownRestock": False,
        "outRestock": True,
        "blockedUncommitted": ["offset", "outOfStock", "shippingProfile"],
        "explicitUnknown": 1,
        "unchangedSiblingsAfterUnsavedStock": 2,
    }


def summarize(data):
    same(data["sources"], sources())
    for k in ("treatment", "previous", "controls"):
        version = data[k]["versions"]
        need(version["wordpress"] == "7.2" and version["woocommerce"] == "11.4.1")
    current, decisions = campaign(data["treatment"], True)
    old, _ = campaign(data["previous"], False)
    for k in ("available", "editions", "carts", "openCarts", "outCarts"):
        need(current[k] == old[k])
    need(decisions["pairs"] == 10 * ROUNDS * (ROUNDS - 1) // 2)
    need(decisions["proofExact"] == decisions["pairs"] - decisions["quiet"])
    return {
        "scope": "Three disposable WooCommerce stores. Secondary price and restock classification uses synthetic gaps and no device delivery.",
        "previous": old,
        "current": current,
        "decisions": decisions,
        "controls": controls(data["controls"]),
    }


def check():
    result = summarize(frozen())
    same(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False))

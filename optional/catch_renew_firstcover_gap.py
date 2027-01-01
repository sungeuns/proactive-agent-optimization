"""Compare native coupons against all possible integer discounts including zero."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstcover_gap_live as live

OUT = live.ROOT / "results/catch-renew-firstcover-gap.json"
RAW = OUT.parent / "measured" / OUT.name
need = live.need
PIN = "3ebb92d8f41bce33ccc2c49343e845096181b6a87d98119ba5207362bd8a43b7"


def probe(trace, key, price, amt, fare, due, created):
    k, start, end, codes, size, items, totals, method = trace
    need(k == key and start <= end and size > 0)
    need(
        codes
        == ([200, 200, 201, 201] + ([200] if amt else []) + [200] if created else [200])
    )
    need([i[:3] for i in items] == [[0, 1, price - 50000], [1, 1, 50000]])
    need(
        all(0 <= i[3] <= i[2] for i in items)
        and sum(i[3] for i in items) == price - amt
    )
    need(totals == [price, amt, fare, due, []] and due == price - amt + fare)
    need(method == ("flat_rate" if fare else "free_shipping"))


def observe(before, threshold, fee, delta, entry, reverse, key, t):
    *params, stamp, checks = entry
    need(params == [before, threshold, fee, delta] and type(params[0]) is bool)
    need(t <= stamp["at"])
    subtotal = 110000 + delta

    def due(c):
        cost = subtotal - c
        return cost + (fee if (subtotal if before else cost) < threshold else 0)

    feasible = [c for c in range(5001) if due(c) <= 110000]
    raw = due(0)
    expected = {
        "base": 0,
        "all": 5000,
        "selected": 5000 if raw > 110000 else 0,
        "gap": min(max(0, raw - 110000), 5000),
        "least": feasible[0] if feasible else 0,
    }
    arms = live.gap.compare(subtotal, threshold, fee, before)
    need({k: v["coupon"] for k, v in arms.items()} == expected)
    observed = {}
    t = stamp["at"]
    for coupon, (terms, new, ret) in zip(
        sorted(set(expected.values()), reverse=reverse), checks, strict=True
    ):
        key += 1
        need(terms == [threshold, before, fee, coupon] and type(terms[1]) is bool)
        need(t <= new[1] <= new[2] <= ret[1] <= ret[2] < stamp["until"])
        fare = due(coupon) - subtotal + coupon
        probe(new, key, subtotal, coupon, fare, due(coupon), True)
        probe(ret, key, subtotal, coupon, fare, due(coupon), False)
        observed[coupon] = ret[6][3]
        t = ret[2]
    out = {}
    for k, c in expected.items():
        actual = observed[c]
        ok = actual <= 110000
        need(
            arms[k]
            == {
                "coupon": c,
                "shipping": actual + c - subtotal,
                "total": actual,
                "within": ok,
            }
        )
        out[k] = Counter(
            trials=1,
            eligible=int(bool(feasible)),
            within=int(ok),
            missedPossible=int(bool(feasible) and not ok),
            coupons=int(c > 0),
            faceKRW=c,
            couponOnFailureKRW=c if not ok else 0,
            aboveInitial=int(actual > raw),
            rescued=int(raw > 110000 and ok),
        )
    return out, key, t


def summarize(data):
    need([d["zone"] for d in data] == ["UTC", "Asia/Seoul"])
    result = {}
    by = {"before": {}, "after": {}}
    carts = 0
    for store in data:
        v = store["versions"]
        need(
            v["timezone"] == store["zone"]
            and v["wordpress"] == "7.2"
            and v["woocommerce"] == "11.4.1"
        )
        need(len(set(store["ids"])) == len(store["ids"]) == 2 and store["orders"] == 0)
        key = t = 0
        reverse = store["zone"] != "UTC"
        for params, entry in zip(
            live.PARAMS[::-1] if reverse else live.PARAMS, store["records"], strict=True
        ):
            out, key, t = observe(*params, entry, reverse, key, t)
            for k, stats in out.items():
                result.setdefault(k, Counter()).update(stats)
                by["before" if params[0] else "after"].setdefault(k, Counter()).update(
                    stats
                )
        carts += key
    return {
        "total": result,
        "byRule": by,
        "carts": carts,
        "reopened": carts,
        "orders": 0,
        "sourceHashes": live.fingerprint(),
        "scope": "Local fixed cart coupons, KRW, shared cart for equal amounts, observed face value only. No order, checkout or payment.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return live.gap.shipping.book.decode(raw)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))

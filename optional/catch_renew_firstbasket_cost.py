"""Audit query fan-out, contents, cost and timeliness for the same physical cart."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstbasket_cost_live as live

need = live.need
OUT = live.ROOT / "results/catch-renew-firstbasket-cost.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "c21cf2679175646463817942061982c4256fb2a0a1e721fee7f619ddfe8b616f"


def cart(trace, n, create):
    key, at, end, codes, size, items, totals, method = trace
    need(key == n and at <= end and size > 0)
    need(codes == ([200, 200] + [201] * n + [200] if create else [200]))
    need(items == [[i, 1, 11000, 11000] for i in range(n)])
    subtotal = n * 11000
    shipping = 0 if n == 10 else 5000
    need(totals == [subtotal, 0, shipping, subtotal + shipping, []])
    need(method == ("flat_rate" if shipping else "free_shipping"))
    return subtotal + shipping


def compare(s, n, entry):
    ids = s["ids"]
    need(entry["n"] == n and entry["start"][1] >= s["stamp"]["at"])
    reference = cart(entry["start"], n, True)
    order = live.MODES if s["zone"] == "UTC" else live.MODES[::-1]
    result = {}
    last = entry["start"][2] * 1000
    for mode, m in zip(order, entry["modes"], strict=True):
        need(
            mode == m["mode"]
            and last <= m["begin"] <= m["end"] < s["stamp"]["until"] * 1000
        )
        dt = m["end"] - m["begin"]
        count = n if mode in ("repeat", "item") else 1
        need(len(m["reads"]) == count)
        rec = Counter(
            productGET=count, cartGET=1, elapsedMs=dt, over2500ms=int(dt >= 2500)
        )
        start = m["begin"] // 1000
        for i, (trace, sizes, path, rows) in enumerate(m["reads"]):
            a, b, codes, size, total, pages = trace
            need(
                start <= a <= b
                and codes == [200]
                and pages == 1
                and size == sizes[0] > sizes[1] > 0
            )
            start = b
            slots = (
                [i] if mode == "item" else list(range(n if mode == "chosen" else 10))
            )
            need(
                rows == {f"INBOX-{i}": [ids[i], 11000] for i in slots}
                and total == len(slots)
            )
            group = [ids[i] for i in slots] if mode in ("item", "chosen") else []
            need(path == len(live.cart.path(group, mode not in ("repeat", "full"))))
            rec.update(
                productBody=size,
                productGzip=sizes[1],
                productPath=path,
                exposedIDs=len(group),
            )
        need(start <= m["cart"][1] <= m["cart"][2] <= m["end"] // 1000)
        need(reference == m["total"] == cart(m["cart"], n, False))
        raw, zipped = m["bytes"]
        need(raw == m["cart"][4] and 0 < zipped < raw)
        rec.update(
            cartBody=raw,
            cartGzip=zipped,
            combinedGzip=rec["productGzip"] + zipped,
            combinedBody=rec["productBody"] + raw,
        )
        result[mode] = rec
        last = m["end"]
    return result


def summarize(data):
    need(data["sources"] == live.fingerprint())
    need([s["zone"] for s in data["stores"]] == ["UTC", "Asia/Seoul"])
    total = {str(i): {mode: Counter() for mode in live.MODES} for i in live.SIZES}
    for s in data["stores"]:
        need(len(s["ids"]) == len(set(s["ids"])) == 10 and s["orders"] == 0)
        need(
            s["version"]["timezone"] == s["zone"]
            and s["version"]["woocommerce"] == "11.4.1"
            and s["version"]["wordpress"] == "7.2"
        )
        for n, entry in zip(live.SIZES, s["runs"], strict=True):
            for mode, r in compare(s, n, entry).items():
                total[str(n)][mode].update(r)
    return {
        "total": total,
        "stores": 2,
        "checks": 40,
        "orders": 0,
        "scope": "Each cell sums two stores, one guest basket each. PHP REST body sizes and gzip level 6, excluding HTTP. Local timing includes process startup. No delivery.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return live.basket.decode(raw)


def check():
    r = summarize(frozen())
    need(json.loads(OUT.read_bytes()) == r)
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]["10"]))

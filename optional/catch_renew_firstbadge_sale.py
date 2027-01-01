"""Audit the real-time guest quotes, page fields and Chromium receipts offline."""

import json
import re
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstbadge as app

from . import catch_renew_firstbadge_sale_capture as cap

need = app.need
lab = cap.lab
MEASURED = cap.ROOT / "results/measured/catch-renew-firstbadge-sale.json"
REPORT = MEASURED.parents[1] / MEASURED.name
PIN = "e06bdd1596dd13bf146d55e5226e4712252f5972398994f74552edbb14de0b20"
POSITIVE = ("fresh", "again", "renew")
NEGATIVE = ("same", "fee", "stock", "late", "adjust")


def epoch(s):
    dt = datetime.fromisoformat(s)
    need(dt.tzinfo and dt.microsecond == 0)
    return int(dt.timestamp())


def page(d, prices, store, start, stop, stock=True):
    price = prices[-1]
    need(
        d["price"] == price
        and d["bytes"] > 50000
        and re.fullmatch("[a-f0-9]{64}", d["hash"])
    )
    o = d["offer"]
    need(o["price"] == str(price) and o["priceCurrency"] == "KRW")
    need(
        o["availability"]
        == "https://schema.org/" + ("InStock" if stock else "OutOfStock")
    )
    need((epoch(o["validFrom"]), epoch(o["validThrough"])) == (start, stop))
    if not stock:
        need(d["api"] == [] and d["sentence"] is None and not d["markup"])
        return
    ref = app.record(store, "OW-D", max(len(prices) - 4, 1), prices[-5:])
    [fragment] = d["markup"]
    need(d["api"] == app.read(fragment, store, "OW-D", price) == ref)
    need(d["sentence"] == app.label(ref))
    need(lab.text_row(d["sentence"]) == ref | {"store": "local"})


def closed(row, stop):
    need(
        row["close"]
        == {"price": 125000, "onSale": False, "orders": 0, "holds": 0, "customers": 0}
    )
    q = row["regular"]
    need(
        q["status"] == 201
        and q["result"] == {"items": 125000, "fee": 0, "total": 125000}
    )
    need(stop * 1000 < q["begin"] <= q["end"])
    return q["end"]


def verify(doc):
    need(doc["sources"] == cap.sources() and doc["browser"] == "153.0.8010.12")
    seq = iter(doc["events"])
    scores = {arm: Counter() for arm in lab.ARMS}
    found = set()
    receipt_slack = []
    cards = 0
    total = 0
    for i, zone in enumerate(("Asia/Seoul", "UTC")):
        boot = next(seq)
        need(boot["versions"]["timezone"] == zone)
        need(
            boot["versions"]["wordpress"] == "7.2"
            and boot["versions"]["woocommerce"] == "11.4.1"
        )
        need(boot["seed"] == {"id": 10, "theme": "ipsum", "price": 105000})
        for j, flip in enumerate((bool(i), not i)):
            first = next(seq)
            need(
                first["reset"] == {"previous": 125000 if j else 105000, "price": 105000}
            )
            for mode in ("on", "off"):
                need(first[mode] == {"saved": mode == "on", "price": 105000})
            about = first["start"]
            start = about["start"]
            stop = about["stop"]
            need(about["zone"] == zone and about["flip"] is flip and stop - start == 13)
            before = first["first"]
            store = before["api"]["store"]
            need(store not in found and re.fullmatch("fb-[a-zA-Z0-9]{16}", store))
            found.add(store)
            prices = [105000, 118000]
            page(before, prices, store, start, stop)
            t = first["initial"]["at"]
            need(
                start * 1000 <= t < stop * 1000
                and first["initial"] == {"amount": 118000, "at": t, "stock": True}
            )
            # A delayed message is delivered after the stock probe. Rebuild capture order.
            rows = [next(seq) for _ in range(11)]
            order = ["again", "same", "fee"]
            if flip:
                order.reverse()
            for k, name in zip(
                (0, 1, 2, 3, 6, 4, 8, 9),
                ("fresh", *order, "late", "stock", "renew", "adjust"),
                strict=True,
            ):
                if name == "renew":
                    before = rows[5]["baseline"]
                    page(before, prices, store, start, stop)
                    need(t <= rows[5]["at"] < stop * 1000 <= rows[6]["at"])
                    t = closed(rows[7], stop)
                    prices.append(125000)
                    start = epoch(rows[k]["after"]["offer"]["validFrom"])
                    need(start >= stop)
                    stop = start + 6
                if name == "adjust":
                    start += 1
                event = rows[k]
                need(event["name"] == name)
                saves = (
                    [105000]
                    if name in ("fresh", "renew", "adjust")
                    else [104000 if name == "same" else 118000, 105000]
                )
                for saved, value in zip(event["saves"], saves, strict=True):
                    need(t <= saved["at"] < stop * 1000 and saved["amount"] == value)
                    need(saved["stock"] == (name != "stock" or value != 105000))
                    if value != prices[-1]:
                        prices.append(value)
                    t = saved["at"]
                after = event["after"]
                page(after, prices, store, start, stop, name != "stock")
                need(
                    event["candidates"]
                    == lab.choose(before, after, "".join(after["markup"]))
                )
                quote = event["cart"]
                t0 = event["at"]
                need(
                    t <= quote["begin"] <= quote["end"] < stop * 1000
                    and quote["end"] <= t0
                )
                if name == "stock":
                    need(
                        quote["status"] == 400
                        and quote["result"]
                        == {"error": "woocommerce_rest_product_out_of_stock"}
                    )
                else:
                    fee = 5001 if name == "fee" else 5000
                    need(
                        quote["status"] == 201
                        and quote["result"]
                        == {"items": 105000, "fee": fee, "total": 105000 + fee}
                    )
                need((t0 >= stop * 1000) == (name == "late"))
                displayed = event["cards"]
                need(
                    [c["key"] for c in displayed]
                    == ([] if name in ("late", "stock", "fee") else event["candidates"])
                )
                t = quote["end"] if name == "late" else t0
                for card in displayed:
                    arm = card["key"]
                    need(card["text"] == arm + " · OW-D · 110,000원")
                    need(t0 <= card["append"] <= card["shown"] < stop * 1000)
                    scores[arm][name] += 1
                    if name in POSITIVE:
                        receipt_slack.append(stop * 1000 - card["shown"])
                    t = max(t, card["shown"])
                    cards += 1
                total += 1
                before = after
            closed(rows[-1], stop)
    need(next(seq, None) is None and len(found) == 4 and total == 32)
    counts = {
        arm: {
            "shown": {k: s[k] for k in POSITIVE + NEGATIVE},
            "timely": sum(s[n] for n in POSITIVE),
            "unwanted": sum(s[n] for n in NEGATIVE),
        }
        for arm, s in scores.items()
    }
    return {
        "measurement": PIN,
        "verifier": sha256(Path(__file__).read_bytes()).hexdigest(),
        "browser": doc["browser"],
        "shops": 2,
        "saleWindows": 8,
        "opportunities": 12,
        "negativeControls": 20,
        "cartTests": total,
        "regularCartTests": 8,
        "cards": cards,
        "minTimelyMarginMs": min(receipt_slack),
        "counts": counts,
    }


def replay():
    raw = MEASURED.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(app.decode(raw))


def check():
    result = replay()
    need(result == app.decode(REPORT.read_bytes()))
    return result


if __name__ == "__main__":
    print(
        json.dumps(
            {k: [v["timely"], v["unwanted"]] for k, v in check()["counts"].items()}
        )
    )

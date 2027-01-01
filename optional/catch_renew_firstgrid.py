"""Reconstruct every displayed card from individual reads, carts, and clock times."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstgrid_capture as capture

ROOT = capture.ROOT
live = capture.live
arms = live.arms
need = arms.need
REPORT = ROOT / "results/catch-renew-firstgrid.json"
RAW = REPORT.parent / "measured" / REPORT.name
PIN = "032cd61725a8b1066d004c096927d311f56d63d54a267fbb65e973014b9103be"


def validate(row, ids):
    kind, slot = row["kind"], row["slot"]
    pid = ids[slot]
    base = row["base"]
    sale = row["sale"]
    snapshot = sale["rows"]
    stop = row["stop"]
    need(stop % 1000 == 0 and row["before"] <= sale["at"] <= row["start"] < stop)
    need(len(base) == 24 and len(snapshot) == 24)
    for i, code in enumerate(ids):
        expected = {
            "id": code,
            "sku": f"OW-{i + 1:02}",
            "name": f"여행 가방 {i // 3 + 1}호",
            "price": 118000,
            "stock": True,
            "start": stop // 1000 - 30,
            "stop": stop // 1000,
        }
        need(base[i] == expected)
        if i == slot and kind != "unchanged":
            expected.update(price=105000, stock=kind != "stock")
        need(snapshot[i] == expected)
    if kind == "stale":
        need(
            row["restore"]["rows"] == base
            and sale["at"] <= row["restore"]["at"] <= row["start"]
        )
    else:
        need(row["restore"] is None)
    need(arms.native(row["api"], base) == snapshot)
    docs = arms.snapshot(snapshot, row["api"])
    watch = arms.watches(base, kind)
    keys = arms.MODES
    hits = row["hits"]
    need(set(row["decisions"]) == set(keys))
    need(len(hits) == (0 if kind == "off" else len(keys)))
    if kind != "off":
        need(set(dict(hits)) == set(keys))
    expected_cards = {}
    counters = {}
    for name in keys:
        d = row["decisions"][name]
        summary = Counter(
            display=0,
            errors=0,
            gets=0,
            guestReads=0,
            guestAdds=0,
            bytes=0,
            gzip=0,
            candidates=0,
        )
        counters[name] = summary
        if kind == "off":
            need(d == {"candidates": []})
            continue
        need(
            row["start"]
            <= d["begin"]
            <= dict(hits)[name]
            <= d["received"]
            <= d["parsed"]
            < stop
        )
        raw = docs[name]
        need(d["body"] == arms.metadata(raw))
        summary.update(gets=1, bytes=d["body"]["length"], gzip=d["body"]["gzip"])
        chosen = arms.select(name, raw, base, watch, d["received"])
        eligible = (name != "one" or slot == 0) and kind not in ("stock", "unchanged")
        need(d["candidates"] == chosen == ([pid] if eligible else []))
        if not chosen:
            need(not any(key in d for key in ("quote", "at", "allowed")))
            continue
        summary.update(candidates=1, guestReads=1, guestAdds=1)
        q = d["quote"]
        price = 118000 if kind == "stale" else 105000
        fee = 5001 if kind == "fee" else 5000
        need(q["result"] == {"fee": fee, "items": price, "total": price + fee})
        need(
            q["begin"] >= d["parsed"]
            and q["end"] < stop
            and (d["at"] >= stop) == (kind == "late")
        )
        need(
            d["allowed"] == arms.approve(snapshot[slot], q, d["at"]) == (kind == "sale")
        )
        if d["allowed"]:
            expected_cards[name + " · " + snapshot[slot]["sku"]] = d["at"]
    cards = row["screen"]
    need(
        {card["key"] for card in cards} == set(expected_cards)
        and len(cards) == len(expected_cards)
    )
    for card in cards:
        key = card["key"]
        need(card["text"] == key + " · 110,000원")
        need(expected_cards[key] <= card["append"] <= card["shown"] < stop)
        counters[key.split(" · ")[0]]["display"] += 1
    need(
        row["closed"]
        == {"prices": [125000] * 24, "orders": 0, "holds": 0, "customers": 0}
    )
    return counters


def summarize(raw):
    need(len(raw["stores"]) == 2 and raw["sources"] == capture.sources())
    totals = {name: Counter() for name in arms.MODES}
    lead = []
    positive = []
    controls = Counter()
    for zone, shop in zip(arms.ZONES, raw["stores"], strict=True):
        v = shop["versions"]
        need(
            v["timezone"] == zone
            and v["wordpress"] == "7.2"
            and v["woocommerce"] == "11.4.1"
        )
        ids = shop["ids"]
        need(len(set(ids)) == len(ids) == 24 and sorted(ids) == ids)
        trials = shop["trials"]
        need([(t["kind"], t["slot"]) for t in trials] == arms.schedule(zone))
        for t in trials:
            counts = validate(t, ids)
            if t["kind"] == "sale":
                positive.append(t["slot"])
            else:
                controls[t["kind"]] += 1
            lead.extend(t["stop"] - c["shown"] for c in t["screen"])
            for mode in arms.MODES:
                totals[mode].update(counts[mode])
    need(
        sorted(positive) == list(range(24)) and controls == {k: 2 for k in arms.CONTROL}
    )
    for key, row in totals.items():
        need(row["gets"] == 34 and row["display"] == (1 if key == "one" else 24))
        row["requests"] = row["gets"] + row["guestReads"] + row["guestAdds"]
    need(totals["graph"] == totals["both"])
    return {
        "input": PIN,
        "browser": raw["browser"],
        "opportunities": 24,
        "controls": controls,
        "minimumLeadMs": min(lead),
        "totals": totals,
    }


def replay():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return summarize(json.loads(raw, object_pairs_hook=arms.reader.unique))


def check():
    result = replay()
    need(json.loads(REPORT.read_bytes()) == result)
    return result


if __name__ == "__main__":
    print(json.dumps(check()))

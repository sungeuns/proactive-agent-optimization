"""Replay sparse eligibility and verify every time, packet, control cart and screen."""

import base64
import json
import sys
import zlib
from collections import Counter
from dataclasses import replace

from tools import offerwatch_renew_rateshift as feed

from . import catch_renew_crossing_woo as wc
from . import catch_renew_rateshift_capture as capture
from . import catch_renew_rateshift_live as live
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

OUT = capture.path("first").with_name("catch-renew-rateshift.json")
PINS = {
    "first": "406562dcf709887251f237e9107358c60f17ed4706635d0c89f7ecff5480ad41",
    "repeat": "45bf7a3f60b7b37ab24e0bf66a4fc8fef6b4c85aab32bcafb9ef3a122fab6761",
}
M = 10**6
LIMIT = 1600 * M
ITEMS = [f"RS-{j:03d}" for j in range(240)]
LAST = ITEMS[-1]


def read(mode):
    data = capture.path(mode).read_bytes()
    need(sha(data) == PINS[mode])
    doc = json.loads(data)
    need(doc["mode"] == mode and doc["sources"] == capture.sources())
    return doc["shop"]


def screen(row, at, eligible):
    issued = row["issued"]
    need(len(issued) == int(at is not None))
    if issued:
        ((begin, done, hint),) = issued
        need(at <= begin <= done and hint > 0)
    frames = row["frames"]
    need(len(frames) == 155)
    previous = count = longest = 0
    last = None
    start = None
    unclear = False
    for i, (t, label) in enumerate(frames):
        need(
            type(t) is int
            and t >= max(i * 20 * M, previous)
            and label in ("blank", "unknown", LAST)
        )
        unclear |= label == "unknown" or t - previous > 100 * M
        previous = t
        if label == LAST:
            need(issued and t >= begin)
            if start is None:
                count += 1
                start = t
            longest = max(longest, t - start)
            last = t
        else:
            start = None
    if unclear:
        return "unknown"
    if count == 0:
        return "miss" if eligible else "quiet"
    if not eligible:
        return "wrong"
    if (
        count != 1
        or longest < 1000 * M
        or not any(last < t < 3000 * M and k == "blank" for t, k in frames)
    ):
        return "short"
    return "shown"


def cart(row, metrics, unit, shipping, fee):
    need(row["arm"] == "one")
    expected = {
        "status": 201,
        "unit": unit,
        "shipping": shipping,
        "fee": fee,
        "total": unit + shipping + fee,
    }
    same(row["bill"], expected, "cart discrepancy")
    value = wc.audit_trace(row, [["POST", "lab-quote", 200]], 0, metrics)
    return value["tx"] + value["rx"]


def cold(old, now, fmt):
    base = replace(old, revision=0)
    return live.describe(
        [feed.publish(feed.packet(base, old, now + 3000, full=True), fmt)]
    )[0][1]


def trial(r, books, caps, metrics, early=False):
    scene, fmt, arm, now = (r[k] for k in ("scene", "fmt", "arm", "start"))
    old = live.board(books["old" if scene == "drift" else "before"], 1)
    new = live.board(books["now"], 3)
    prior = dict(old.prices)
    prices = dict(new.prices)
    parts = live.material(old, new, now + 3000, fmt, arm)
    same(r["parts"], live.describe(parts), "body bytes")
    if arm == "gap":
        try:
            feed.accept(old, parts[0], fmt, now)
        except feed.Refresh:
            pass
        else:
            raise ValueError("missed base mismatch")
    if arm != "wake":
        result, until = feed.accept(old, parts[-1], fmt, now)
        expected = (
            replace(new, free=100000)
            if arm == "unit"
            else replace(new, prices=old.prices)
            if arm == "rule"
            else new
        )
        need(result == expected and until == now + 3000)
    due = 0
    wants = []
    possible = set()
    for sku, (t, take) in zip(ITEMS, r["admits"], strict=True):
        need(type(t) is int and t >= due)
        due = t
        need(prior[sku] + 4000 > caps[sku] and prices[sku] + 4000 > caps[sku])
        ok = sku != LAST or scene not in ("fee", "withdraw")
        if prices[sku] <= caps[sku] and ok:
            possible.add(sku)
        check = prior[sku] if arm == "rule" else prices[sku]
        alert = arm == "wake" or (arm != "unit" and check <= caps[sku])
        need(take is alert)
        if take:
            wants.append(sku)
    need(len(possible) == (9 if scene in ("fee", "withdraw") else 10))
    need(len(r["work"]) <= len(wants))
    observed = None
    hits = set()
    size = 0
    if early:
        due = 0
    for j, (sku, t, at, row, accepted) in enumerate(r["work"]):
        need(sku == wants[j] and due <= t < LIMIT and at - t >= row["ns"])
        need(r["admits"][ITEMS.index(sku)][0] <= t)
        size += cart(row, metrics, prices[sku], 0, int(sku == LAST and scene == "fee"))
        due = at
        need(accepted is (at < LIMIT and sku in possible))
        if accepted:
            hits.add(sku)
            if sku == LAST:
                observed = at
    if len(r["work"]) < len(wants):
        need(due >= LIMIT or LIMIT - due < 5 * M)
    body = sum(v[0] for v in r["parts"])
    zipped = sum(v[1] for v in r["parts"])
    return {
        "case": scene,
        "format": fmt,
        "method": arm,
        "eligible": len(possible),
        "candidates": len(wants),
        "falseQueue": len(set(wants) - possible),
        "unqueued": len(possible - set(wants)),
        "checked": len(r["work"]),
        "timely": len(hits),
        "missed": len(possible - hits),
        "screen": screen(r, observed, LAST in possible),
        "readyUs": r["admits"][-1][0] // 1000,
        "cartHTTPBytes": size,
        "registerGzip": cold(old, now, fmt),
        "body": body,
        "gzip": zipped,
        "allWarmBytes": size + len(ITEMS) * (zipped + 4 * (arm == "gap")),
    }


def audit(shop, rep, *, pipeline=None):
    wc.validate_install(shop)
    hashes = {}
    for name, image in shop["images"].items():
        b = zlib.decompress(base64.b64decode(image, validate=True))
        need(len(b) == 620 * 170 * 4)
        hashes[sha(b)] = name
    need(set(hashes.values()) == {LAST, "blank"} and hashes == shop["templates"])
    prices, caps, old = live.profile(rep)
    need(list(shop["rs_ids"]) == ITEMS and len(set(shop["rs_ids"].values())) == 240)
    need(sum(old[k] != p for k, p in prices.items()) == 20)
    books = shop["books"]
    tick = shop["public"]["at"]
    for name, values, rate in [
        ("old", old, 100000),
        ("before", prices, 100000),
        ("now", prices, 95000),
    ]:
        rec = books[name]
        need(
            tick < rec["at"]
            and rec
            == {"min": rate, "rate": 4000, "prices": values, "fee": "", "at": rec["at"]}
        )
        tick = rec["at"]
    metrics = iter(shop["metrics"])
    for key, rate in [("paid", 4000), ("free", 0)]:
        need(list(shop[key]) == ITEMS)
        for sku in ITEMS:
            cart(shop[key][sku], metrics, prices[sku], rate, 0)
    edits = iter(shop["edits"])
    order = [
        (s, f, a)
        for s, methods in (
            ("clean", "unit wake full rule patch"),
            ("drift", "unit wake full rule patch gap"),
            ("fee", "patch"),
            ("withdraw", "patch"),
        )
        for f in ("html", "json")
        for a in methods.split()
    ]
    if pipeline is not None:
        need(
            rep == 2
            and [t["early"] for t in shop["trials"]] == [x[2] for x in pipeline]
        )
        order = [("drift", fmt, arm) for fmt, arm, _ in pipeline]
    fee = False
    results = []
    for row, key in zip(
        shop["trials"], order[::-1] if rep == 1 else order, strict=True
    ):
        need(tuple(row[x] for x in ("scene", "fmt", "arm")) == key)
        if fee != (key[0] == "fee"):
            fee = not fee
            edit = next(edits)
            need(
                tick <= edit["at"] < row["start"]
                and edit
                == (books["now"] | {"at": edit["at"], "fee": LAST if fee else ""})
            )
        need(row["start"] > tick)
        results.append(
            trial(row, books, caps, metrics, pipeline is not None and row["early"])
        )
        tick = row["start"] + 3000
    need(next(metrics, None) is None and next(edits, None) is None)
    return results


def rotate():
    """Sensitivity only. Move the entire request order over fixed observed service slots."""
    per_offset = [0] * len(ITEMS)
    slots = waves = 0
    for index, mode in enumerate(PINS):
        prices, caps, _ = live.profile(index)
        target = [prices[k] <= caps[k] for k in ITEMS]
        need(sum(target) == 10)
        for row in read(mode)["trials"]:
            if row["arm"] != "wake":
                continue
            active = sum(at < LIMIT for _, _, at, _, _ in row["work"])
            slots += active
            waves += 1
            for offset in range(len(ITEMS)):
                order = target[offset:] + target[:offset]
                per_offset[offset] += sum(order[:active])
    need(sum(per_offset) == slots * 10)
    return {"waves": waves, "slots": slots, "perOffset": per_offset}


def payload():
    rows = [
        {"store": key, **rec}
        for i, key in enumerate(PINS)
        for rec in audit(read(key), i)
    ]
    return {
        "sources": PINS,
        "controls": 960,
        "rotatedWake": rotate(),
        "screen": dict(Counter(r["screen"] for r in rows)),
        "runs": rows,
    }


def main():
    d = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(d, indent=2) + "\n")
    same(d, json.loads(OUT.read_bytes()), "summary mismatch")
    print(
        len(d["runs"]),
        "windows",
        d["screen"],
        sum(x["checked"] for x in d["runs"]),
        "trial carts",
    )


if __name__ == "__main__":
    main()

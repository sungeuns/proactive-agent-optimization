"""Offline reconstruction of publication, admission, each isolated cart and one screen."""

import base64
import json
import sys
import zlib
from datetime import datetime
from itertools import pairwise, product
from random import Random

from . import catch_renew_crossing_woo as wc
from . import catch_renew_floor_capture as cap
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import IDS, VERSIONS, same

PINS = {
    "first": "ed413fe90e58a3758d3518394dc285537b3290529ee1fcd9a3af54be6743d81e",
    "repeat": "b98dca439125aea0a10b938427911400cad20155ef9cef87de16d242321b3e80",
}
OUT = cap.path("first").with_name("catch-renew-floor.json")
N, MS, INDEX = 2000, 1_000_000, 1000
STOP = 1600 * MS
EDIT = ("pending", "drop", "refresh")
BASE = ("unit", "later", "floor")
FORMATS = ("html", "ld")


def read(mode):
    b = cap.path(mode).read_bytes()
    need(sha(b) == PINS[mode])
    d = json.loads(b)
    need(d["sources"] == cap.sources() and d["mode"] == mode)
    return d["shop"]


def population(scene, rep):
    rng = Random(20261230 + rep)
    order = [i for i in range(N) if i != INDEX]
    rng.shuffle(order)
    size = {"medium": 200, "dense": N}.get(scene, 20)
    positive = set(order[: size - 1]) | {INDEX}
    previous = set(order[19:39]) if scene == "edit" else set()
    budgets = [rng.randrange(95000, 99000) for _ in range(N)]
    for i in positive | previous:
        budgets[i] = 99000 + int(i in previous)
    return budgets, previous


def listed(r, *, offset=0):
    s = r["slate"]
    at = s["base"] * 1000
    need(0 < s["state"]["at"] <= s["ready"] <= r["public"]["at"] < at)
    need(s["state"]["counts"] == [2, 2, 0])
    item = s["catalog"]["OW-A"]
    need("Current price is: &#8361;95,000." in item["html"])
    product = item["offer"]
    (offer,) = product["offers"]
    until = offer["validThrough"]
    need(
        int(datetime.fromisoformat(until).timestamp()) * 1000
        == item["until"]
        == at + 3000
    )
    need(
        product["sku"] == "OW-A"
        and offer["price"] == "95000"
        and offer["priceCurrency"] == "KRW"
    )
    need(r["public"]["items"]["OW-A"] == [10, 95000, True, True])
    need(r["public"]["held"]["OW-A"] == 0)
    changed = r["scene"] == "edit"
    need(r["public"]["rates"] == {"04524": 4000, "63122": 4000 + int(changed)})
    need(len(r["boards"]) == 1 + changed)
    rates = []
    for rev, packet in enumerate(r["boards"]):
        amount = (
            None
            if r["arm"] == "unit"
            else 4000 + offset + int(rev == 0 and r["scene"] in ("stale", "edit"))
        )
        rates.append(amount)
        if r["fmt"] == "html":
            extra = "" if amount is None else f"<p>KR 63122 배송비 {amount:,}원</p>"
            need(
                packet
                == item["html"] + f'<time datetime="{until}">{until}</time>' + extra
            )
        else:
            data = json.loads(packet)
            (region,) = [
                q
                for q in data["offers"][0]["shippingDetails"]
                if q["shippingDestination"][0]["postalCode"] == ["63122"]
            ]
            if amount is not None:
                need(
                    region.pop("shippingRate")
                    == {"value": amount, "currency": "KRW", "@type": "MonetaryAmount"}
                )
            same(data, product, "offer changed")
    if changed:
        need(r["change"]["counts"] == [2, 2, 0])
        t = (r["change"]["at"] - at) * MS
        need(t >= 420 * MS)
        return rates, t
    need(r["change"] is None)
    return rates, None


def admission(r, caps, rates, change):
    arm = r["arm"]
    count = 1 + int(arm == "refresh")
    need(len(r["decisions"]) == N * count)
    expected = []
    for j, (i, v, t, amount) in enumerate(r["decisions"]):
        need((i, v) == (j % N, j // N + 1) and amount == rates[v - 1])
        if j:
            need(t >= r["decisions"][j - 1][2])
        due = change if v == 2 else 0 if r["scene"] == "burst" else (i // 5) * MS
        need(type(t) is int and t >= due)
        if change is not None and v == 1:
            need(t < change)
        if (amount or 0) + 95000 <= caps[i]:
            expected.append((False, i, v, t))
        elif arm == "later":
            expected.append((True, i, v, max(t, due + 450 * MS)))
    prior = 0
    requests = r["requests"]
    for (_, i, v, t), (client, rev, arrived) in zip(
        sorted(expected, key=lambda x: (x[2], x[0], x[1])), requests, strict=True
    ):
        need(
            (client, rev) == (i, v)
            and type(arrived) is int
            and arrived >= max(prior, t)
        )
        prior = arrived
        if change is not None and v == 1:
            need(arrived < change)
    return peak100(requests)


def peak100(requests):
    left = peak = 0
    for right, (_, _, stamp) in enumerate(requests):
        while stamp - requests[left][2] >= 100 * MS:
            left += 1
        peak = max(peak, right - left + 1)
    return peak


def cart(reply, rate, fee, metrics):
    same(
        reply["bill"],
        {
            "unit": 95000,
            "shipping": rate,
            "total": 95000 + rate + fee,
            "status": 201,
            "fee": fee,
        },
        "cart inconsistent",
    )
    need(reply["arm"] == "one")
    return wc.audit_trace(reply, [["POST", "lab-quote", 200]], 0, metrics)


def display(r, eligible):
    frames, issued = r["frames"], r["issued"]
    need(len(frames) == 155 and len(issued) <= int(INDEX in eligible))
    if issued:
        begin, end, token = issued[0]
        need(eligible[INDEX] <= begin < STOP and begin <= end and token > 0)
    labels = [x for t, x in frames]
    need(set(labels) <= {"blank", "99000", "unknown"})
    need(frames[0][0] <= 100 * MS)
    stripes = sum(
        b == "99000" and a != "99000" for a, b in pairwise(["blank", *labels])
    )
    span = unknown = last_visible = 0
    prev = first = None
    for j, (t, label) in enumerate(frames):
        need(type(t) is int and t >= j * 20 * MS and (not j or t > prev))
        if label == "99000":
            need(issued and begin <= t < 3000 * MS)
            if first is None:
                first = t
            span = max(span, t - first)
            last_visible = t
        else:
            first = None
        unknown += label == "unknown"
        prev = t
    complete = not unknown and max(b[0] - a[0] for a, b in pairwise(frames)) <= 100 * MS
    success = (
        complete
        and stripes == 1
        and span >= 1000 * MS
        and any(
            last_visible < t < 3000 * MS and label == "blank" for t, label in frames
        )
    )
    return "unknown" if not complete else "shown" if success else "miss"


def wave(r, rep, metrics):
    scene = r["scene"]
    rates, change = listed(r)
    budgets, old = population(scene, rep)
    peak = admission(r, budgets, rates, change)
    return score(r, rep, metrics, budgets, old, peak, change)


def score(r, rep, metrics, budgets, old, peak, change):
    scene, arm = r["scene"], r["arm"]
    edit = scene == "edit"
    fee = int(scene == "fee")
    cart(r["check"], 4000 + int(edit), fee, metrics)
    work, requests = r["work"], r["requests"]
    need(not edit or work)
    if arm in ("drop", "refresh"):
        queue = requests[:1] + [x for x in requests if x[1] == 2]
    else:
        queue = requests
    need(len(work) <= len(queue))
    credited = {}
    taps = wire = last = 0
    revoked = dict(r["revoked"])
    need(len(revoked) == len(r["revoked"]) == (len(work) if scene == "off" else 0))
    for j, (i, v, start, end, received, reply, ok) in enumerate(work):
        need(queue[j][:2] == [i, v] and queue[j][2] <= start < STOP)
        need(last <= start and start + reply["ns"] <= end <= received)
        last = received
        obsolete = edit and j == 0
        if obsolete:
            need(end < change < received)
        if scene == "off":
            need(end <= revoked[i] <= received)
        stats = cart(reply, 4000 + int(obsolete), fee, metrics)
        wire += stats["tx"] + stats["rx"]
        taps += stats["callbacks"]
        success = (
            received < STOP
            and not obsolete
            and i not in revoked
            and budgets[i] >= 99000 + fee
        )
        need(ok is success)
        if success:
            need(i not in credited)
            credited[i] = received
    if len(queue) > len(work):
        need(last >= STOP or (len(work) > 0 and STOP - last < 10 * MS))
    cart(r["after"], 4000, fee, metrics)
    # A withdrawal is injected only at the client receiving a bill. No denominator
    # for unserved clients can be inferred from this safety control.
    valid = None if scene == "off" else sum(b >= 99000 + fee for b in budgets)
    need(not credited if valid is None else len(credited) <= valid)
    return {
        "shop": rep,
        "scene": scene,
        "format": r["fmt"],
        "arm": arm,
        "eligible": valid,
        "revoked": len(revoked),
        "requests": len(requests),
        "peak100": peak,
        "carts": len(work),
        "api": taps,
        "bytes": wire,
        "publication": sum(len(body.encode()) for body in r["boards"]),
        "deliveredBodyBytes": N
        * sum(len(s.encode()) for s in r["boards"][: 1 + int(arm == "refresh")]),
        "hits": len(credited),
        "retained": len(old.intersection(credited)),
        "new": len(credited.keys() - old) if edit else 0,
        "display": display(r, credited),
        "probe": INDEX in credited,
        "lastMs": round(last / MS, 2),
        "cartNs": [x[5]["ns"] for x in work],
    }


def installation(meta):
    wc.validate_install(meta)
    need(meta["versions"] == VERSIONS and meta["ids"] == IDS)
    need(set(meta["images"]) == {"blank", "99000", "99001"})
    pictures = {}
    for k, s in meta["images"].items():
        raw = zlib.decompress(base64.b64decode(s, validate=True))
        need(len(raw) == 620 * 170 * 4)
        pictures[sha(raw)] = k
    need(len(pictures) == 3 and pictures == meta["templates"])


def audit(meta, rep):
    installation(meta)
    scenes = (
        ["rare"] if rep else ["rare", "medium", "dense", "burst", "stale", "fee", "off"]
    )
    keys = list(product(scenes, FORMATS, BASE)) + list(product(["edit"], FORMATS, EDIT))
    if rep:
        keys.reverse()
    metrics = iter(meta["metrics"])
    results = []
    for r, key in zip(meta["runs"], keys, strict=True):
        need((r["scene"], r["fmt"], r["arm"]) == key)
        results.append(wave(r, rep, metrics))
    need(next(metrics, None) is None)
    return results


def payload():
    rows = [r for rep, m in enumerate(PINS) for r in audit(read(m), rep)]
    return {"perWave": N, "source": PINS, "results": rows}


def main():
    obj = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(obj, indent=2) + "\n")
    same(obj, json.loads(OUT.read_bytes()), "result mismatch")
    print(len(obj["results"]), "waves audited", sha(OUT.read_bytes()))


if __name__ == "__main__":
    main()

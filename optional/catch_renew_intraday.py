"""Link actual WooCommerce saves to guest checks and virtual-screen outcomes."""

import base64
import json
import sys
import zlib
from collections import Counter
from itertools import pairwise
from statistics import median

from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_intraday_capture as capture
from . import catch_renew_intraday_cases as plan
from . import catch_renew_reprice as prev
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "92edf6327730f10a824e63dabb9f538c31cb3c98a41ca4ec497fb8240de1312d",
    "repeat": "b56acfe27bc4dcb7faee1f7481e8611df797cf2379710a0c2e7bf01107211d4d",
}
OUT = capture.path("first").with_name("catch-renew-intraday.json")
MS = 10**6
SKU = plan.KEY[1]


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    r = json.loads(raw)
    need(r["mode"] == mode and r["sources"] == capture.sources())
    return r["shop"]


def cart(entry, after, metrics, total, available=True, fee=0):
    at, end, v = entry
    need(at >= after and end - at >= v["ns"] and v["arm"] == "one")
    bill = (
        {
            "status": 201,
            "unit": total - 4000,
            "shipping": 4000 + fee,
            "fee": 0,
            "total": total + fee,
        }
        if available
        else {"status": 400, "error": prev.wc.OUT}
    )
    same(v["bill"], bill, "price and availability")
    prev.wc.audit_trace(v, [["POST", "lab-quote", 200]], 0, metrics)
    return end


def event(x, after, total, stock):
    (save,) = x["events"]
    tick = save[0]
    need(after // MS <= x["before"] <= tick <= x["after"])
    same(save[1:], [total, stock], "hook")
    same(x["saved"], [total, stock], "saved item")
    return x["after"] * MS


def check_steps(rows, plan_steps, clock, metrics):
    for (save, proof), (total, availability, wait) in zip(
        rows, plan_steps, strict=True
    ):
        clock = event(save, clock, total, availability)
        clock = cart(proof, clock, metrics, total, availability)
        clock = max(clock, (save["events"][0][0] + wait) * MS)
    return clock


def reference(saves, registration):
    # Directly track each uninterrupted, purchasable, same-price run.
    events = [s["events"][0] for s in saves]
    high = 0
    previous = None
    edge = registration
    for (stamp, value, stock), (end, _, _) in pairwise(events):
        need(stamp < end)
        if previous != (value, stock):
            edge = max(stamp, registration)
        if stock and value > plan.LOW:
            high = max(high, end - edge)
        previous = (value, stock)
    return high


def lane(case, r, method, fmt, metrics, saves, after, *, transport=None):
    scene = case["scene"]
    start = case["start"]
    end = start + plan.SPAN
    ms = reference(saves, r["joined"])
    weekly = scene != "weak_week"
    appropriate = weekly and ms >= plan.D and scene not in ("withdraw", "fee")
    need(appropriate == (scene in plan.CAUSES))
    body = plan.body(saves, fmt, method)
    same(r["source"], [len(body), sha(body)], "source")
    now, rows, minimum = plan.a.decode(body)
    same(now, plan.KEY + [len(saves), start, end, 1, 100000], "offer")
    need(minimum == plan.METHODS[method])
    allowed = minimum == 0 or ms >= minimum
    if minimum:
        day = start // plan.a.a.DAY * plan.a.a.DAY
        actual = any(
            stock
            and price > 100000
            and day + right - max(day + left, r["joined"]) >= minimum
            for left, right, price, stock in rows
        )
        need(allowed == actual)
    dropped = scene == "lost" and method != "retry"
    if dropped:
        need(r["published"] is r["at"] is None and not r["woke"])
    else:
        floor = (start + (500 if scene == "lost" else plan.LAG.get(scene, 0))) * MS
        need(max(floor, after) <= r["published"] <= r["at"])
    should = not dropped and scene != "expired" and allowed and weekly
    # Publication can race a read as the 1,420 ms display reserve is crossed.
    if transport is not None and (
        r["published"] // MS > end - 1420
        or r["at"] // MS > end - 1420
        and not r["items"]
    ):
        should = False
    expected = (
        [{"sku": SKU, "revision": len(saves), "total": 100000, "until": end}]
        if should
        else []
    )
    same(r["items"], expected, "MCP data")
    claimed = False
    if r["cart"]:
        need(expected and r["woke"] and r["at"] // MS < start + 2550)
        stop = cart(r["cart"], r["at"], metrics, 100000, True, int(scene == "fee"))
        withdrawn = scene == "withdraw"
        same(r["revoked"], {"status": "revoked"} if withdrawn else None, "revocation")
        same(r["again"], [] if withdrawn else expected, "receipt")
        reason = "revoked" if withdrawn else "cart" if scene == "fee" else "claimed"
        claimed = reason == "claimed"
        same(
            r["claim"],
            {"status": reason, "items": expected if claimed else []},
            "claim",
        )
        same(r["end"], expected if scene == "fee" else [], "consumption")
    else:
        need(all(r[k] is None for k in ("again", "revoked", "claim", "end")))
    if r["issued"]:
        t, done, hint = r["issued"]
        need(claimed and stop <= t <= done and hint > 0 and t // MS < start + 2550)
        need(r["timeout"] == duration(end, t // MS))
    else:
        need(r["timeout"] is None)
    screen, lag = prev.visible(r, case["frames"], start * MS, SKU, appropriate)
    return {
        "scene": scene,
        **(transport(case, r, after) if transport else {}),
        "method": method,
        "format": fmt,
        "highMs": ms,
        "eligible": appropriate,
        "intervals": len(rows),
        "bytes": len(body),
        "receivedBytes": 0 if dropped else len(body),
        "lost": dropped,
        "publicationMs": None if dropped else r["published"] // MS - start,
        "woke": r["woke"],
        "cart": bool(r["cart"]),
        "issued": bool(r["issued"]),
        "screen": screen,
        "firstMs": lag,
    }


def audit(shop, repeat, *, transport=None):
    prev.wc.validate_install(shop)
    need(
        list(shop["catalog"]) == prev.ITEMS and len(set(shop["catalog"].values())) == 12
    )
    need(set(shop["images"]) == set(prev.ITEMS) | {"blank"})
    pixels = {}
    for name, v in shop["images"].items():
        data = zlib.decompress(base64.b64decode(v, validate=True))
        need(len(data) == 620 * 170 * 4)
        pixels[sha(data)] = name
    need(len(pixels) == 13 and pixels == shop["templates"])
    clock = shop["public"]["at"] * MS
    metrics = iter(shop["metrics"])
    cases = list(plan.STEPS)
    records = []
    for n, (case, scene) in enumerate(
        zip(shop["runs"], cases[::-1] if repeat else cases, strict=True)
    ):
        need(
            case["scene"] == scene
            and len(case["lanes"]) == 10
            and len(case["frames"]) == 166
        )
        clock = check_steps(case["prior"], plan.first(scene), clock, metrics)
        for r in case["lanes"]:
            need(clock // MS <= r["joined"] <= case["ready"] // MS)
            clock = r["joined"] * MS
        clock = check_steps(case["moves"], plan.STEPS[scene], case["ready"], metrics)
        clock = event(case["final"], clock, plan.LOW, 1)
        saves = [p[0] for p in case["prior"] + case["moves"]] + [case["final"]]
        start = case["start"]
        need(saves[-1]["events"][0][0] == start)
        need(sha(plan.history(scene, start // plan.a.a.DAY)) == case["history"])
        clock = cart(case["fresh"], clock, metrics, plan.LOW)
        if scene == "fee":
            clock = prev.edited(case["edit"], clock, SKU, True, 1)
        else:
            need(case["edit"] is case["reset"] is None)
        for i, r in enumerate(case["lanes"]):
            fmt, method = plan.order(n, i, repeat)
            need((i, fmt, method) == (r["screen"], r["format"], r["method"]))
            records.append(
                lane(case, r, method, fmt, metrics, saves, clock, transport=transport)
            )
        clock = max(t for t, _ in case["frames"][-1])
        if scene == "fee":
            clock = prev.edited(case["reset"], clock, SKU, False, 1)
        clock = check_steps([case["restored"]], [(plan.HIGH, 1, 0)], clock, metrics)
    need(next(metrics, None) is None)
    return records


def summarize(rows):
    success = [r["firstMs"] for r in rows if r["screen"] == "shown"]
    return {
        "cases": len(rows),
        "screens": dict(Counter(x["screen"] for x in rows)),
        "medianMs": median(success) if success else None,
        **{
            k: sum(x[k] for x in rows)
            for k in (
                "eligible",
                "intervals",
                "bytes",
                "receivedBytes",
                "lost",
                "woke",
                "cart",
                "issued",
            )
        },
    }


def payload():
    data = []
    for mode in PINS:
        data.extend({"store": mode, **r} for r in audit(read(mode), mode == "repeat"))
    return {
        "sources": PINS,
        "summary": summarize(data),
        "methods": {
            m: summarize([r for r in data if r["method"] == m]) for m in plan.METHODS
        },
        "groups": {
            m: {
                f: summarize([r for r in data if r["method"] == m and r["format"] == f])
                for f in ("html", "json")
            }
            for m in plan.METHODS
        },
        "rows": data,
    }


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), result, "intraday")
    print("intraday", result["summary"])


if __name__ == "__main__":
    main()

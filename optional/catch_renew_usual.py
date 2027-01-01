"""Reconcile sales evidence, device verdicts, repeated reads and screen observations."""

import base64
import json
import sys
import zlib
from collections import Counter
from statistics import median

from tools import offerwatch_renew_usual as policy
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_reprice as prev
from . import catch_renew_usual_capture as capture
from . import catch_renew_usual_cases as plan
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "bfdef3de85fea1b123a8e181d235867739be05c58d85f6392ed4a97df338e53c",
    "repeat": "72554428bd26bedaf32161363227eb0829cce05b4dc5e45c7064b936a61a8ae4",
}
OUT = capture.path("first").with_name("catch-renew-usual.json")
MS = 10**6


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    d = json.loads(raw)
    need(d["mode"] == mode and d["sources"] == capture.sources())
    return d["shop"]


def truth(totals, scene):
    return (
        scene not in ("late", "withdraw")
        and totals[-1] > 100000
        and sum(x >= 105000 for x in totals) >= 5
    )


def decision(report, method, local):
    previous = report[-1]
    if previous is None:
        return "hold"
    if previous <= 100000:
        return "skip"
    if method == "previous":
        return "candidate" if previous >= 105000 else "skip"
    if method == "median":
        if None in report:
            return "hold"
        return "candidate" if sum(x >= 105000 for x in report) >= 4 else "skip"
    if method == "checked":
        # In these two inaccurate reports the seller supplies a complete week.
        known = local + [previous]
        if None not in report and sum(x < sorted(report)[2] for x in known) >= 3:
            return "conflict"
    if sum(x is not None and x >= 105000 for x in report) >= 5:
        return "candidate"
    if sum(x is not None and x < 105000 for x in report) >= 3:
        return "skip"
    return "hold"


def window(case, metrics, index, reverse, clock, *, guard=None):
    sku = case["sku"]
    scene = case["scene"]
    start = case["start"]
    expiry = start + 4000
    need(list(case["base"]) == prev.ITEMS)
    for baseline in case["base"].values():
        clock = prev.cart(baseline, clock, 0, metrics)
    shop = []
    known = []
    for j, (day, cost) in enumerate(zip(case["days"], plan.FEES[scene], strict=True)):
        clock = prev.edited(day["on"], clock, sku, True, cost)
        clock = prev.cart(day["quote"], clock, cost, metrics)
        shop.append(day["quote"][2]["bill"]["total"])
        if guard or j in (0, 3, 5):
            clock = prev.cart(day["check"], clock, cost, metrics)
            known.append(day["check"][2]["bill"]["total"])
        else:
            need(day["check"] is None)
        if j == 6:
            clock = prev.cart(day["other"], clock, 0, metrics)
        else:
            need(day["other"] is None)
        clock = prev.edited(day["off"], clock, sku, False, cost)
    clock = prev.cart(case["now"], clock, 0, metrics)
    current = clock // MS
    if scene == "late":
        clock = prev.edited(case["edit"], clock, sku, True, 1)
    else:
        need(case["edit"] is None and case["reset"] is None)
    need(prev.cart(case["proof"], clock, int(scene == "late"), metrics) < start * MS)
    appropriate = truth(shop, scene)
    report = plan.report(scene, shop)
    rows = [["Demo", sku, prev.ZONE, 3, current, 96000, 4000, 1, expiry]]
    crossed = report[-1] is not None and report[-1] > 100000
    if report[-1] is not None:
        rows.insert(
            0,
            [
                "Demo",
                sku,
                prev.ZONE,
                2,
                case["days"][-1]["quote"][1] // MS,
                96000,
                report[-1] - 96000,
                1,
                current,
            ],
        )
    expected = (
        [{"sku": sku, "revision": 3, "total": 100000, "until": expiry}]
        if crossed and scene != "withdraw"
        else []
    )
    need(len(case["lanes"]) == 10)
    out = []
    for i, r in enumerate(case["lanes"]):
        fmt, m = (guard.plan if guard else plan).order(i, index, reverse)
        need((i, fmt, m) == (r["screen"], r["format"], r["method"]))
        method = "third" if guard else m
        body = policy.publish(rows, fmt, method, report)
        wire = body + (guard.plan.marker(m, report) if guard else b"")
        need(sha(wire) == r["sha"] and len(wire) == r["bytes"])
        observed = policy.assess(
            body,
            fmt,
            method,
            100000,
            5000,
            sample=known if method == "checked" else None,
        )
        need(observed == decision(report, method, known))
        if guard:
            observed = guard.review(r, known, report, observed, start)
        need(observed == r["verdict"])
        need(start * MS <= r["start"] <= r["published"] <= r["at"])
        need(type(r["woke"]) is bool and (not r["woke"] or expected))
        same(r["items"], expected, "local MCP result")
        if r["cart"]:
            need(observed == "candidate" and r["woke"])
            same(r["again"], expected, "second MCP read")
            end = prev.cart(r["cart"], r["at"], int(scene == "late"), metrics)
        else:
            need(r["again"] is None)
        if r["issued"]:
            at, done, hint = r["issued"]
            need(r["cart"] and end <= at <= done and hint > 0 and scene != "late")
            need(at // MS < start + 2550 and r["timeout"] == duration(expiry, at // MS))
        else:
            need(r["timeout"] is None)
        outcome, lag = prev.visible(r, case["frames"], start * MS, sku, appropriate)
        out.append(
            {
                "scene": scene,
                "sku": sku,
                "category": plan.CATEGORIES[scene],
                "format": fmt,
                "method": m,
                "screen": outcome,
                "firstMs": lag,
                "eligible": appropriate,
                "bytes": len(wire),
                **({"reads": len(r["read"])} if guard else {}),
                "decision": observed,
                "woke": r["woke"],
                "recheck": bool(r["cart"]),
                "sent": bool(r["issued"]),
            }
        )
    end = max(t for t, _ in case["frames"][-1])
    if scene == "late":
        end = prev.edited(case["reset"], end, sku, False, 1)
    return out, end


def audit(shop, reverse, *, guard=None):
    prev.wc.validate_install(shop)
    need(
        list(shop["catalog"]) == prev.ITEMS and len(set(shop["catalog"].values())) == 12
    )
    need(set(shop["images"]) == set(prev.ITEMS) | {"blank"})
    stamps = {}
    for k, v in shop["images"].items():
        raw = zlib.decompress(base64.b64decode(v, validate=True))
        need(len(raw) == 620 * 170 * 4)
        stamps[sha(raw)] = k
    need(len(stamps) == 13 and stamps == shop["templates"])
    metrics = iter(shop["metrics"])
    clock = shop["public"]["at"] * MS
    results = []
    cases = (guard.plan if guard else plan).CASES
    if reverse:
        cases = cases[::-1]
    for i, (case, pair) in enumerate(zip(shop["runs"], cases, strict=True)):
        need((case["scene"], case["sku"]) == pair)
        subset, clock = window(case, metrics, i, reverse, clock, guard=guard)
        results.extend(subset)
    need(next(metrics, None) is None)
    return results


def recap(rows):
    shown = [x["firstMs"] for x in rows if x["screen"] == "shown"]
    return {
        "cases": len(rows),
        "screens": dict(Counter(x["screen"] for x in rows)),
        "decisions": dict(Counter(x["decision"] for x in rows)),
        "medianMs": median(shown) if shown else None,
        **{
            k: sum(x[k] for x in rows)
            for k in ("bytes", "eligible", "woke", "recheck", "sent")
        },
    }


def payload():
    runs = [
        {"store": mode, **r}
        for mode in PINS
        for r in audit(read(mode), mode == "repeat")
    ]
    return {
        "sources": PINS,
        "total": recap(runs),
        "groups": {
            category: {
                m: {
                    f: recap(
                        [
                            x
                            for x in runs
                            if x["category"] == category
                            and x["method"] == m
                            and x["format"] == f
                        ]
                    )
                    for f in ("html", "json")
                }
                for m in policy.METHODS
            }
            for category in dict.fromkeys(plan.CATEGORIES.values())
        },
        "runs": runs,
    }


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), result, "week receipts")
    print("usual", result["total"])


if __name__ == "__main__":
    main()

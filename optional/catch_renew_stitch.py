"""Reconcile sales evidence, device verdicts, repeated reads and screen observations."""

import base64
import json
import sys
import zlib
from collections import Counter
from statistics import median

from tools import offerwatch_renew_arrival as policy
from tools import offerwatch_renew_stitch as merge
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_reprice as prev
from . import catch_renew_stitch_capture as capture
from . import catch_renew_stitch_cases as plan
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "13183edfdaa33ddaef5983a138e08b6670974fe392aa287f3eb5c2a36e347c4c",
    "repeat": "349c397ed79e3ff07a962632bfde9fd7793d96780de9e39df4bb2fe8673223ed",
}
OUT = capture.path("first").with_name("catch-renew-stitch.json")
MS = 10**6


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    d = json.loads(raw)
    need(d["mode"] == mode and d["sources"] == capture.sources())
    return d["shop"]


def truth(totals, scene):
    return (
        scene not in ("late", "withdraw", "retract")
        and totals[-1] > 100000
        and sum(x >= 105000 for x in totals) >= 5
    )


def reference(sku, day, method, archives):
    # Rebuild day votes using counts rather than the runtime's branch rules.
    rows = []
    for raw in archives:
        key, date, kind, values = policy.archive(raw)
        need(kind == "week")
        rows.append(
            values if key == ["Demo", sku, plan.ZONE] and date == day else [None] * 7
        )
    size, threshold = {
        "single": (1, 1),
        "both": (2, 2),
        "union": (2, 1),
        "vote": (3, 2),
        "best": (1, 1),
    }[method]
    if method == "best":
        rows.sort(key=lambda row: sum(x is not None for x in row), reverse=True)
    result = []
    for col in zip(*rows[:size], strict=True):
        frequencies = Counter(x for x in col if x is not None)
        passing = [v for v, n in frequencies.items() if n >= threshold]
        result.append(passing[0] if len(passing) == 1 else None)
    return result


def decision(seller, observed):
    if not truth(seller, ""):
        return "skip"
    if observed[-1] is None:
        return "hold"
    if (
        observed[-1] != seller[-1]
        or sum(x is not None and x < 105000 for x in observed) >= 3
    ):
        return "conflict"
    return (
        "candidate"
        if sum(x is not None and x >= 105000 for x in observed) >= 5
        else "hold"
    )


def window(case, metrics, index, reverse, clock):
    sku, scene, start = case["sku"], case["scene"], case["start"]
    expiry = start + 4000
    shop = []
    known = [[], [], []]
    for j, (day, cost) in enumerate(zip(case["days"], plan.FEES[scene], strict=True)):
        clock = prev.edited(day["on"], clock, sku, True, cost)
        clock = prev.cart(day["quote"], clock, cost, metrics)
        shop.append(day["quote"][2]["bill"]["total"])
        for target, check in zip(known, day["check"], strict=True):
            clock = prev.cart(check, clock, cost, metrics)
            target.append(check[2]["bill"]["total"])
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
    need(all(x == shop for x in known))
    appropriate = truth(shop, scene)
    need(len(case["lanes"]) == 10)
    seller = (
        plan.old.report("subtle" if scene in plan.ERRORS else scene, shop)
        if scene in plan.ERRORS + ("obvious", "subtle")
        else shop
    )
    out = []
    for i, r in enumerate(case["lanes"]):
        fmt, m = plan.order(i, index, reverse)
        need((i, fmt, m) == (r["screen"], r["format"], r["method"]))
        need(case["now"][1] <= r["enrolled"] <= case["proof"][0])
        body, archives = plan.inputs(scene, sku, shop, known, current, expiry, fmt, m)
        same(
            r["source"],
            [[len(x), sha(x)] for x in (body, *archives)],
            "seller and three histories",
        )
        day = current // policy.DAY
        key = ["Demo", sku, plan.ZONE]
        votes = reference(sku, day, m, archives)
        archive = merge.combine(body, archives, m)
        need(archive == policy.history(key, votes, day, compact=True))
        same(r["combined"], [len(archive), sha(archive)], "combined history")
        observed = decision(seller, votes)
        need(
            policy.compare(
                policy.decode(body),
                policy.archive(archive),
                key,
                100000,
                5000,
                consent=True,
            )
            == observed
        )
        expected = (
            [{"sku": sku, "revision": 9, "total": 100000, "until": expiry}]
            if observed == "candidate"
            else []
        )
        need(
            start * MS
            <= r["start"]
            <= r["offerAt"]
            <= r["mergeAt"]
            <= r["published"]
            <= r["at"]
        )
        need(r["mergeAt"] >= (start + 250) * MS)
        need(type(r["woke"]) is bool)
        if r["correction"] is not None:
            need(
                scene == "retract"
                and r["cart"]
                and r["at"] <= r["correction"] <= r["cart"][0]
            )
        same(r["items"], expected, "local MCP result")
        status = None
        if r["cart"]:
            need(expected and r["woke"])
            withdraw = scene == "withdraw"
            status = {"late": "cart", "withdraw": "revoked", "retract": "pending"}.get(
                scene, "claimed"
            )
            need((r["correction"] is not None) == (scene == "retract"))
            same(
                r["revoked"], {"status": "revoked"} if withdraw else None, "withdrawal"
            )
            same(
                r["again"],
                [] if withdraw or scene == "retract" else expected,
                "second MCP read",
            )
            end = prev.cart(r["cart"], r["at"], int(scene == "late"), metrics)
            same(
                r["claim"],
                {"status": status, "items": expected if status == "claimed" else []},
                "private cart",
            )
            same(r["final"], expected if scene == "late" else [], "final MCP read")
        else:
            need(all(r[k] is None for k in ("again", "claim", "final", "revoked")))
        if r["issued"]:
            at, done, hint = r["issued"]
            need(status == "claimed" and end <= at <= done and hint > 0)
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
                "bytes": len(body),
                "historyBytes": len(archive),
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


def audit(shop, reverse):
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
    cases = plan.CASES
    if reverse:
        cases = cases[::-1]
    for i, (case, pair) in enumerate(zip(shop["runs"], cases, strict=True)):
        need((case["scene"], case["sku"]) == pair)
        subset, clock = window(case, metrics, i, reverse, clock)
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
            for k in ("bytes", "historyBytes", "eligible", "woke", "recheck", "sent")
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
        "comparison": {
            part: {
                m: recap(
                    [
                        x
                        for x in runs
                        if (x["category"] == "stress") == extended and x["method"] == m
                    ]
                )
                for m in plan.METHODS
            }
            for part, extended in [("baseline", False), ("stress", True)]
        },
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
                for m in plan.METHODS
            }
            for category in dict.fromkeys(plan.CATEGORIES.values())
        },
        "runs": runs,
    }


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), result, "multi-source receipts")
    print("stitch", result["total"])


if __name__ == "__main__":
    main()

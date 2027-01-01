"""Reconcile sales evidence, device verdicts, repeated reads and screen observations."""

import base64
import json
import sys
import zlib
from collections import Counter
from statistics import median

from tools import offerwatch_renew_daybook_agent as policy
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_daybook_capture as capture
from . import catch_renew_daybook_cases as plan
from . import catch_renew_reprice as prev
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "34cb3fd2f36954cd626e27e7bed7cbd8611e59e8e5e93fb01d4898f5a2796eeb",
    "repeat": "eaafbb36ccc79f7500b4f37a4fc00df9a96c55a5d6a4654d64e3e1e9fa771daf",
}
OUT = capture.path("first").with_name("catch-renew-daybook.json")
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


def decision(prices):
    if prices[-1] is not None and prices[-1] <= 100000:
        return "skip"
    if sum(x is not None and x < 105000 for x in prices) >= 3:
        return "skip"
    if (
        prices[-1] is not None
        and sum(x is not None and x >= 105000 for x in prices) >= 5
    ):
        return "candidate"
    return "hold"


def measurement(row, values, metrics, after):
    same(
        row["doc"],
        {"shop": "Demo", "zone": plan.ZONE, "currency": "KRW", "rows": values},
        "public prices",
    )
    need(row["start"] >= after and row["end"] - row["start"] >= row["ns"] > 0)
    (request,) = row["trace"]
    same(request[:3], ["POST", "lab-quote", 200], "price route")
    up, down, compressed, sent, wire, read = request[3:]
    need(all(type(x) is int and x > 0 for x in request[3:]))
    need(
        up >= 100
        and down > 100 + compressed
        and compressed > 10
        and row["ns"] >= sent + wire + read
    )
    stat = next(metrics)
    need(len(stat) == 5 and all(type(x) is int and x >= 0 for x in stat))
    calls, pre, queries, cpu, _ = stat
    need(calls == 0 and queries >= pre > 0 and cpu > 0)
    return {
        "calls": 1,
        "rows": len(values),
        "httpBytes": up + down,
        "payloadBytes": compressed,
        "requestBytes": up,
        "responseBytes": down,
        "wallNs": row["ns"],
        "cpuUs": cpu,
        "queries": queries,
    }


def panels_review(panels, clock, metrics, reverse):
    need(len(panels) == 8)
    costs = []
    truth_prices = {sku: [] for sku in plan.SKUS}
    for j, day in enumerate(panels):
        expected = plan.prices(j)
        update = day["update"]
        need(clock // MS <= update["before"] <= update["after"])
        same(update["saved"], expected, "saved product prices")
        same(update["rule"], ["RP-12", plan.ZONE, 6000] if j < 7 else [], "extra fee")
        clock = update["after"] * MS
        rows = [[k, v, 4000, 1] for k, v in expected.items()]
        summary = {"offset": j - 7}
        for method in ("one", "all") if (j + int(reverse)) % 2 else ("all", "one"):
            objects = [day["all"]] if method == "all" else day["one"]
            expected_rows = [rows] if method == "all" else [[x] for x in rows]
            records = []
            for record, prices in zip(objects, expected_rows, strict=True):
                records.append(measurement(record, prices, metrics, clock))
                clock = record["end"]
            summary[method] = records
        for sku, entry in zip(plan.SKUS, day["carts"], strict=True):
            t, end, x = entry
            need(clock <= t and end - t >= x["ns"] and x["arm"] == "one")
            unit = expected[sku]
            shipping = 4000 + 6000 * (j < 7 and sku == "RP-12")
            same(
                x["bill"],
                {
                    "unit": unit,
                    "shipping": shipping,
                    "fee": 0,
                    "total": unit + shipping,
                    "status": 201,
                },
                "guest quote",
            )
            prev.wc.audit_trace(x, [["POST", "lab-quote", 200]], 0, metrics)
            truth_prices[sku].append(x["bill"]["total"])
            clock = end
        costs.append(summary)
    return clock, truth_prices, costs


def window(
    case, metrics, index, reverse, clock, panels, observed_prices, reference=None
):
    sku, scene, start = case["sku"], case["scene"], case["start"]
    expiry = start + 4000
    clock = prev.cart(case["now"], clock, 0, metrics)
    current = clock // MS
    if scene == "late":
        clock = prev.edited(case["edit"], clock, sku, True, 1)
    else:
        need(case["edit"] is None and case["reset"] is None)
    need(prev.cart(case["proof"], clock, int(scene == "late"), metrics) < start * MS)
    appropriate = truth(observed_prices[sku][:-1], scene)
    need(len(case["lanes"]) == 10)
    out = []
    for i, r in enumerate(case["lanes"]):
        fmt, m = plan.order(i, index, reverse)
        need((i, fmt, m) == (r["screen"], r["format"], r["method"]))
        need(case["now"][1] <= r["enrolled"] <= case["proof"][0])
        table, body, archive = plan.inputs(panels, sku, current, expiry, fmt, m)
        same(
            r["source"],
            [[len(x), sha(x)] for x in (table, body, archive)],
            "week and current offer",
        )
        k = plan.SKUS.index(sku)
        history = []
        for j in range(7):
            price = plan.prices(j)[sku] + 4000
            if (
                m == "page"
                and k >= 6
                or m in ("gaps", "carry")
                and j in plan.GAPS.get(list(plan.VALUES)[k], ())
            ):
                price = history[-1] if m == "carry" and history else None
            history.append(price)
        key = ["Demo", sku, plan.ZONE]
        if reference is not None:
            history = reference(m, sku, reverse)
        need(
            archive
            == policy.a.history(key, history, current // policy.a.DAY, compact=False)
        )
        same(
            policy.decode(body), key + [9, current, expiry, 1, 100000], "current total"
        )
        observed = decision(history)
        need(observed == policy.book.decision(history, 100000, 100000, 5000))
        expected = (
            [{"sku": sku, "revision": 9, "total": 100000, "until": expiry}]
            if observed == "candidate"
            else []
        )
        need(start * MS <= r["start"] <= r["published"] <= r["at"])
        need(type(r["woke"]) is bool)
        same(r["items"], expected, "local MCP result")
        status = None
        if r["cart"]:
            need(expected and r["woke"])
            withdraw = scene == "withdraw"
            status = "revoked" if withdraw else "cart" if scene == "late" else "claimed"
            same(
                r["revoked"], {"status": "revoked"} if withdraw else None, "withdrawal"
            )
            same(r["again"], [] if withdraw else expected, "second MCP read")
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


def audit(shop, reverse, review=panels_review, reference=None):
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
    clock, prices, costs = review(shop["panels"], clock, metrics, reverse)
    cases = plan.CASES
    if reverse:
        cases = cases[::-1]
    for i, (case, pair) in enumerate(zip(shop["runs"], cases, strict=True)):
        need((case["scene"], case["sku"]) == pair)
        subset, clock = window(
            case, metrics, i, reverse, clock, shop["panels"], prices, reference
        )
        results.extend(subset)
    need(next(metrics, None) is None)
    return results, costs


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
    runs = []
    costs = []
    for mode in PINS:
        records, measurements = audit(read(mode), mode == "repeat")
        runs.extend({"store": mode, **r} for r in records)
        costs.extend({"store": mode, **x} for x in measurements)
    totals = {}
    for period in ("history", "allDays"):
        totals[period] = {}
        for kind in ("one", "all"):
            sums = Counter()
            for row in costs:
                if period == "allDays" or row["offset"] != 0:
                    for item in row[kind]:
                        sums.update(item)
            totals[period][kind] = dict(sums)
    return {
        "sources": PINS,
        "costs": costs,
        "requests": totals,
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
    same(json.loads(OUT.read_bytes()), result, "daily price retrieval")
    print("daybook", result["total"])


if __name__ == "__main__":
    main()

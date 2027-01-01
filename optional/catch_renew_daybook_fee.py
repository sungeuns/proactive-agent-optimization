"""Verify two surcharge schedules, actual costs and local displays."""

import json
import sys
from collections import Counter

from . import catch_renew_daybook as http
from . import catch_renew_daybook_cases as plan
from . import catch_renew_daybook_fee_capture as capture
from . import catch_renew_daybook_fee_cases as fee
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "376d14061ba46d572426cab7c6c5bcb13d623e3cd7f2dd0c2eb4044900e76c75",
    "repeat": "c6d9b3ab736b4a966f0d63f98bbc18a127b3b1e103fffec14b16ef967450b1ef",
}
OUT = capture.path("first").with_name("catch-renew-daybook-fee.json")


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    data = json.loads(raw)
    need(data["mode"] == mode and data["sources"] == capture.sources())
    return data["shop"]


def extra(j, rep):
    if j == 7:
        return None
    return "RP-04" if j == 6 and rep else "RP-12"


def reference(m, sku, rep):
    need(m in fee.METHODS)
    return [
        plan.prices(j)[sku]
        + 4000
        + 6000 * (sku == extra(0 if m == "stale" else j, rep) and m != "flat")
        for j in range(7)
    ]


def cart(entry, clock, metrics, unit, shipping):
    t, end, row = entry
    need(clock <= t and end - t >= row["ns"] and row["arm"] == "one")
    same(
        row["bill"],
        {
            "unit": unit,
            "shipping": shipping,
            "fee": 0,
            "total": unit + shipping,
            "status": 201,
        },
        "guest",
    )
    cost = http.prev.wc.audit_trace(row, [["POST", "lab-quote", 200]], 0, metrics)
    return end, {
        "calls": cost["http"],
        "httpBytes": cost["tx"] + cost["rx"],
        "wallNs": cost["elapsed"],
        "cpuUs": cost["cpu"],
    }


def review(panels, clock, metrics, rep):
    need(len(panels) == 8)
    prices = {k: [] for k in plan.SKUS}
    costs = []
    for j, p in enumerate(panels):
        u = p["update"]
        target = extra(j, rep)
        need(clock // http.MS <= u["before"] <= u["after"])
        clock = u["after"] * http.MS
        units = plan.prices(j)
        same(u["saved"], units, "catalog")
        same(u["rule"], [target, plan.ZONE, 6000] if target else [], "rule")
        daily = {}
        for kind in fee.order(j, rep):
            cost = Counter()
            if kind != "cart":
                rows = []
                for sku, unit in units.items():
                    shipping = 4000 + 6000 * (sku == target and kind == "exact")
                    row = [sku, unit, shipping, 1]
                    if kind == "flag":
                        row.append(int(sku == target))
                    rows.append(row)
                item = p[kind]
                rec = http.measurement(item, rows, metrics, clock)
                clock = item["end"]
                cost.update(
                    {k: rec[k] for k in ("calls", "httpBytes", "wallNs", "cpuUs")}
                )
            if kind in ("cart", "flag"):
                records = p["carts" if kind == "cart" else "checks"]
                need(
                    list(records)
                    == (plan.SKUS if kind == "cart" else [target] if target else [])
                )
                for k, v in records.items():
                    clock, stats = cart(
                        v, clock, metrics, units[k], 4000 + 6000 * (k == target)
                    )
                    cost.update(stats)
                    if kind == "cart":
                        prices[k].append(v[2]["bill"]["total"])
            daily["flat" if kind == "all" else kind] = dict(cost)
        costs.append(daily)
    for k in plan.SKUS:
        for m in ("cart", "flag", "exact"):
            same(reference(m, k, rep), prices[k][:7], "guest totals")
    return clock, prices, costs


def payload():
    rows = []
    logs = {}
    with fee.configure():
        for mode in PINS:
            out, costs = http.audit(read(mode), mode == "repeat", review, reference)
            logs[mode] = costs
            rows.extend({"store": mode, **x} for x in out)
    past = {}
    for m in ("flat", "cart", "flag", "exact"):
        total = Counter()
        for days in logs.values():
            for p in days[:-1]:
                total.update(p[m])
        past[m] = dict(total)
    return {
        "pins": PINS,
        "costs": logs,
        "history": past,
        "groups": {
            m: http.recap([x for x in rows if x["method"] == m]) for m in fee.METHODS
        },
        "runs": rows,
    }


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), result, "shipping")
    print(
        "shipping",
        result["history"],
        {k: v["screens"] for k, v in result["groups"].items()},
    )


if __name__ == "__main__":
    main()

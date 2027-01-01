"""Offline, step-exact comparison of QuotePulse's two frozen WooCommerce shops."""

import json
import sys
from collections import Counter
from itertools import pairwise

from . import catch_renew_quotepulse_plugin as plugin
from . import catch_renew_quotepulse_repair as repair

CAP = 280000
VERSIONS = ["7.2", "11.4.1", "2.6.18", "8.5.4"]


def equal(actual, expected):
    # In particular, a JSON boolean cannot replace a count.
    if json.dumps(actual, sort_keys=True, allow_nan=False) != json.dumps(
        expected, sort_keys=True, allow_nan=False
    ):
        raise ValueError("QuotePulse observation mismatch")


def cart(params, qty, reverse):
    enabled, target, percent = params
    left = 96000
    if enabled and target == qty:
        left -= 960 * percent
    subtotal = left * qty
    total = subtotal + 97000
    return {
        "lines": [[qty, left, subtotal], [1, 97000, 97000]],
        "raw": [[6, left * 1000000], [6, 97000000000]],
        "steps": [97000 if reverse else subtotal, total],
        "total": total,
    }


def validate(data):
    equal(data["plan"], plugin.PLAN)
    equal(data["zip"], plugin.ZIP)
    equal([s["tables"] for s in data["shops"]], [False, True])
    for shop in data["shops"]:
        equal(shop["versions"], VERSIONS)
        rows = shop["rows"]
        equal(len(rows), 16)
        for change, row in zip(plugin.PLAN, rows, strict=True):
            if change is not None:
                params = change
            equal(row["events"], {"rule": int(change is not None), "product": 0})
            equal(row["units"], [96000, 97000])
            equal(
                row["carts"],
                [cart(params, 2, False), cart(params, 2, True), cart(params, 1, False)],
            )
            equal(isinstance(row["table"], str), True)
            equal(bool(row["table"].strip()), bool(params[0]))
            equal(row["surface"], row["table"] if shop["tables"] else "")
            equal(len(row["html"]), 2)
            equal(all(isinstance(x, str) and x.strip() for x in row["html"]), True)
        equal(
            [r["carts"][2]["total"] for r in rows],
            [193000] * 8 + [186280] + [193000] * 7,
        )
        equal(
            [i for i, (a, b) in enumerate(pairwise(rows), 2) if a["html"] != b["html"]],
            [9, 10],
        )
    off, on = data["shops"]
    for a, b in zip(off["rows"], on["rows"], strict=True):
        equal(a, {**b, "surface": ""})
    model = json.loads(repair.OUT.read_bytes())
    equal(model["rulePlan"], data["plan"])
    equal(model["cap"], CAP)
    totals = [r["carts"][0]["total"] for r in off["rows"]]
    equal(totals, model["basketMinor"])
    equal(len(set(totals)), 9)
    equal(model["entries"], sorted(entries(totals, CAP)))
    equal(model["saveSteps"], schedules(off["rows"])["rule"][1:])
    return model


def schedules(rows):
    # One initial read for every cart-backed policy. Units are always public.
    ticks = {
        "unit": [],
        **{k: [1] for k in ("html", "surface", "product", "rule", "both", "every")},
    }
    for i, (prev, row) in enumerate(pairwise(rows), 2):
        html = any(row[k] != prev[k] for k in ("units", "html"))
        events = row["events"]
        for key, flag in {
            "html": html,
            "surface": html or row["surface"] != prev["surface"],
            "product": events["product"],
            "rule": events["rule"],
            "both": events["product"] or events["rule"],
            "every": True,
        }.items():
            if flag:
                ticks[key].append(i)
    for lost in ticks["rule"][1:]:
        ticks[f"drop{lost:02d}"] = [i for i in ticks["rule"] if i != lost]
    return ticks


def entries(values, cap):
    return {i for i, (a, b) in enumerate(pairwise(values), 2) if a > cap >= b}


def score(truth, seen, cap, queries):
    """Carry-forward disagreement is diagnostic, not a delivered notification."""
    actual = entries(truth, cap)
    signals = entries(seen, cap)
    exact = {i for i in actual & signals if truth[i - 1] == seen[i - 1]}
    pairs = list(zip(truth, seen, strict=True))
    return {
        "trials": 1,
        "queries": queries,
        "steps": len(truth),
        "opportunities": len(actual),
        "signals": len(signals),
        "exact": len(exact),
        "missed": len(actual - exact),
        "wrongTiming": len(signals - actual),
        "late": sum(truth[i - 1] <= cap for i in signals - actual),
        "wrongAmount": sum(truth[i - 1] != seen[i - 1] for i in signals),
        "stale": sum(a != b for a, b in pairs),
        "staleSum": sum(abs(a - b) for a, b in pairs),
        "falseLow": sum(b <= cap < a for a, b in pairs),
        "falseHigh": sum(a <= cap < b for a, b in pairs),
    }


def combine(scores):
    total = Counter()
    for row in scores:
        total.update(row)
    return dict(total)


def compare(rows, caps):
    truth = [r["carts"][0]["total"] for r in rows]
    ticks = schedules(rows)
    observed = {}
    for policy, reads in ticks.items():
        if policy == "unit":
            observed[policy] = [2 * r["units"][0] + r["units"][1] for r in rows]
        else:
            carried = []
            for i, price in enumerate(truth, 1):
                carried.append(price if i in reads else carried[-1])
            observed[policy] = carried
    by_cap = {}
    for cap in caps:
        result = {
            key: score(truth, seen, cap, len(ticks[key]))
            for key, seen in observed.items()
        }
        result["dropAll"] = combine(
            v for k, v in result.items() if k.startswith("drop")
        )
        by_cap[str(cap)] = result
    pooled = {key: combine(r[key] for r in by_cap.values()) for key in by_cap[str(CAP)]}
    return {"checks": ticks, "byCap": by_cap, "allCaps": pooled}


def report():
    data = plugin.frozen()
    model = validate(data)
    totals = model["basketMinor"]
    caps = sorted({p + d for p in totals for d in (-1, 0, 1)} | {CAP})
    equal(len(caps), 28)
    shops = {}
    for shop in data["shops"]:
        output = compare(shop["rows"], caps)
        loss = output["byCap"][str(CAP)]["dropAll"]
        ref = model["results"]["lost1"]["events"]
        for k, alias in [
            ("trials", "trials"),
            ("queries", "reads"),
            ("exact", "same"),
            ("late", "late"),
            ("signals", "caught"),
        ]:
            equal(loss[k], ref[alias])
        shops["shown" if shop["tables"] else "hidden"] = output
    return {"versions": VERSIONS, "caps": caps, "amounts": totals, "stores": shops}


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--json"]):
        raise SystemExit(
            "usage: python3 -B -S -m optional.catch_renew_quotepulse_compare [--json]"
        )
    output = report()
    if len(sys.argv) == 1:
        for shop in output["stores"].values():
            shop[str(CAP)] = shop.pop("byCap")[str(CAP)]
            for group in (shop[str(CAP)], shop["allCaps"], shop["checks"]):
                for key in list(group):
                    if key.startswith("drop") and key != "dropAll":
                        del group[key]
    print(json.dumps(output, sort_keys=True))

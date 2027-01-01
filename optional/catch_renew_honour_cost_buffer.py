"""Future-quarter reserve stress test on daily observations. No market forecast."""

import argparse
import json
from array import array
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from . import catch_renew_honour_cost as main

need = main.need
corpus = main.corpus
PLAN = main.PLAN.with_name("catch-renew-honour-cost-buffer-plan.ko.md")
RESULT = main.RESULT.with_name("catch-renew-honour-cost-buffer.json")
PLAN_HASH = "4c7ec6098d88bc3ca26533937c37c0e057d257d9fc75fc92e022b2eae105fb6b"
RESULT_HASH = "03a5e290ac60357c9c48f481db66b07a27b53f955c75ec0df0b79e2c46293363"
LEVELS = (95, 99)
MONTHS = ("07", "08", "09")
POLICIES = (
    "markdown",
    *(
        f"{kind}_{p}"
        for p in LEVELS
        for kind in ("global", "additional", "bucket", "bucket_add")
    ),
)
METRICS = ("reserved", "known_reserved", "short", "shortfall")


def read(cache):
    """Read each date explicitly and fail on duplicate rows rather than backfill."""
    start = date(2026, 7, 1)
    days = {(start + timedelta(days=k)).isoformat().encode(): k for k in range(92)}
    panel = {}
    memo = {}
    info = {"daily_rows": [0] * 92, "sources": []}
    for m in MONTHS:
        path = cache / f"pricecatcher_2026-{m}.csv"
        n = 0
        with path.open("rb") as f:
            need(next(f).strip() == b"date,premise_code,item_code,price")
            for line in f:
                day, shop, sku, quote = line.rstrip().split(b",")
                need(day[5:7] == m.encode() and shop.isdigit() and sku.isdigit())
                i = days[day]
                if quote not in memo:
                    memo[quote] = corpus.cents(quote)
                key = int(shop), int(sku)
                if key not in panel:
                    panel[key] = array("i", [-1]) * 92
                need(panel[key][i] == -1)
                panel[key][i] = memo[quote]
                info["daily_rows"][i] += 1
                n += 1
        info["sources"].append(
            {"rows": n, "file": path.name, "sha256": corpus.digest(path)}
        )
    info["pairs"] = len(panel)
    return panel, info


def quantile(values, percent):
    rank = ((len(values) + 1) * percent + 99) // 100
    need(1 <= rank <= len(values))
    return sorted(values)[rank - 1]


def calibrate(panel):
    groups = defaultdict(list)
    for store in panel.values():
        for prices in store.values():
            for i in range(1, 89):
                data = main.known_at(prices, i)
                if data is not None:
                    row = main.evaluate(prices, i)
                    if row[5]:
                        entry = (row[7], row[12])
                        groups["all"].append(entry)
                        groups[data[1]].append(entry)
    return {
        k: {
            "n": len(samples),
            "quantiles": {
                str(p): [quantile(v, p) for v in zip(*samples, strict=True)]
                for p in LEVELS
            }
            if len(samples) >= 200
            else {},
        }
        for k, samples in groups.items()
    }


def reserves(fit, cut, bucket):
    common = fit["all"]["quantiles"]
    local = fit.get(bucket, {}).get("quantiles") or common
    out = {"markdown": cut}
    for p in LEVELS:
        a, b = common[str(p)]
        c, d = local[str(p)]
        out.update(
            {
                f"global_{p}": a,
                f"additional_{p}": cut + b,
                f"bucket_{p}": c,
                f"bucket_add_{p}": cut + d,
            }
        )
    return out


def score(panel, fit):
    months = {
        m: {
            "base": Counter(
                {k: 0 for k in ("offers", "known", "exposure", "fallback")}
            ),
            "methods": {p: Counter(dict.fromkeys(METRICS, 0)) for p in POLICIES},
        }
        for m in MONTHS
    }
    for prices in panel.values():
        for day in range(1, 89):
            feature = main.known_at(prices, day)
            if feature is None:
                continue
            cut, bucket = feature
            budgets = reserves(fit, cut, bucket)
            row = main.evaluate(prices, day)
            group = months[MONTHS[(day >= 31) + (day >= 62)]]
            b = group["base"]
            b["offers"] += 1
            b["known"] += row[5]
            b["exposure"] += row[7]
            b["fallback"] += int(fit.get(bucket, {}).get("n", 0) < 200)
            for key, amount in budgets.items():
                acc = group["methods"][key]
                acc["reserved"] += amount
                acc["known_reserved"] += amount * row[5]
                acc["short"] += int(row[7] > amount)
                acc["shortfall"] += max(0, row[7] - amount)
    return months


def replay(cache=corpus.CACHE):
    panel, info = main.input_for(cache, 2025)
    need(info == main.verified()["2025"]["source"])
    fit = calibrate(panel)
    del panel
    panel, test = read(cache)
    return {"source": test, "fit": fit, "months": score(panel, fit)}


def totals(doc):
    monthly = list(doc["months"].values())
    return (
        {k: sum(m["base"][k] for m in monthly) for k in monthly[0]["base"]},
        {
            p: {k: sum(m["methods"][p][k] for m in monthly) for k in METRICS}
            for p in POLICIES
        },
    )


def validate(doc):
    src = doc["source"]
    need(len(src["daily_rows"]) == 92 and 0 < src["pairs"] <= sum(src["daily_rows"]))
    i = 0
    for m, n, f in zip(MONTHS, (31, 31, 30), src["sources"], strict=True):
        need(f["file"] == f"pricecatcher_2026-{m}.csv")
        need(f["rows"] == sum(src["daily_rows"][i : i + n]))
        need(len(bytes.fromhex(f["sha256"])) == 32)
        i += n
    fit = doc["fit"]
    known = main.totals(main.verified()["2025"]["observed"])["all"]["known"]
    need(fit["all"]["n"] == known == sum(v["n"] for k, v in fit.items() if k != "all"))
    for v in fit.values():
        q = v["quantiles"]
        if v["n"] < 200:
            need(q == {} and v["n"] > 0)
        else:
            need(set(q) == {"95", "99"})
            for pair in q.values():
                need(len(pair) == 2 and pair[0] >= pair[1] >= 0)
            need(all(a <= b for a, b in zip(q["95"], q["99"], strict=True)))
    need(set(doc["months"]) == set(MONTHS))
    for group in doc["months"].values():
        b = group["base"]
        need(0 <= b["fallback"] <= b["offers"] and 0 < b["known"] <= b["offers"])
        methods = group["methods"]
        need(set(methods) == set(POLICIES))
        for a in methods.values():
            need(set(a) == set(METRICS))
            need(all(type(n) is int and n >= 0 for n in a.values()))
            need(
                a["short"] <= b["known"]
                and a["short"] <= a["shortfall"] <= b["exposure"]
            )
            need(a["known_reserved"] <= a["reserved"])
            need(a["shortfall"] + a["known_reserved"] >= b["exposure"])
        for k in ("global", "additional", "bucket", "bucket_add"):
            a, z = (methods[k + "_" + str(level)] for level in LEVELS)
            need(
                a["reserved"] <= z["reserved"]
                and a["known_reserved"] <= z["known_reserved"]
            )
            need(a["short"] >= z["short"] and a["shortfall"] >= z["shortfall"])
        for p in LEVELS:
            x, y = fit["all"]["quantiles"][str(p)]
            for key, n in (("reserved", b["offers"]), ("known_reserved", b["known"])):
                need(methods[f"global_{p}"][key] == x * n)
                need(
                    methods[f"additional_{p}"][key] == y * n + methods["markdown"][key]
                )
            for key in ("short", "shortfall"):
                need(methods[f"additional_{p}"][key] <= methods["markdown"][key])
                need(methods[f"bucket_add_{p}"][key] <= methods["markdown"][key])
    return doc


def verified():
    need(corpus.digest(PLAN) == PLAN_HASH and corpus.digest(RESULT) == RESULT_HASH)
    return validate(json.loads(RESULT.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--cache", type=Path, default=corpus.CACHE)
    args = parser.parse_args()
    data = verified()
    if args.replay:
        need(data == replay(args.cache))
    print(data["fit"]["all"])
    denominator, scores = totals(data)
    print(denominator)
    for label, d in scores.items():
        print(label, d)

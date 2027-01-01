"""Hypothetical independent, per-watch checkout counts on fixed receipt schedules."""

import argparse
from itertools import pairwise
from pathlib import Path

from . import catch_factor as factor
from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-cart.json"
PLAN = ROOT / "research/catch-cart-plan.ko.md"
PLAN_SHA = "34623eec3141e13d95d59ac763a34e9a07ede150f483f55c2001e126c86842f5"
PIN = "8184c77346f2b44a95ecf80b995ab70e48a16839f7292f67245fb09135822fb5"
METHODS = (
    "every",
    "shop_change",
    "shop_drop",
    "sku_change",
    "sku_drop",
    "affordable",
    "pending",
)
FIELDS = (*METHODS, "html", "unsupported", "first", "html_first")
SCOPES = ("all", "active")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    token = f'PIN = "{PIN}"'.encode()
    need(code.count(token) == 1)
    return factor.retail.sources() | {
        "factor": factor.PIN,
        "schedule": digest(Path(factor.paths.__file__).read_bytes()),
        "plan": PLAN_SHA,
        "analysis": digest(code.replace(token, b'PIN = ""')),
        "changes": "Aggregate modeled, per-watch additional checkout requests only. No real checkouts.",
    }


def timeline(shops, size):
    """Index the possible receipt intervals once, before applying outage patterns."""
    costs = {
        (u, t): [[0] * len(FIELDS) for _ in SCOPES]
        for t in range(2, size)
        for u in range(max(1, t - 3), t)
    }
    watches = target = active = 0
    for shop in shops:
        # An hour with a blank price has no incoming or outgoing price edge.
        changed, fell = [0] * size, [0] * size
        for _, prices in shop:
            need(len(prices) == size)
            for t in range(2, size):
                p, q = prices[t - 1], prices[t]
                if p and q and p != q:
                    changed[t] = t
                    if p > q:
                        fell[t] = t
        for t in range(2, size):
            changed[t] = changed[t] or changed[t - 1]
            fell[t] = fell[t] or fell[t - 1]
        for cap, prices in shop:
            watches += 1
            n = len(factor.ceiling.episodes(prices, cap))
            target += n
            active += n > 0
            # Keep disjoint cohorts for accumulation, then combine for the total.
            cohort = int(n > 0)
            change = drop = high = 0
            for t in range(2, size):
                before, now = prices[t - 1], prices[t]
                if not now:
                    high = 0
                    continue
                if before:
                    if before != now:
                        change = t
                    if before > now:
                        drop = t
                    if before > cap:
                        high = t - 1
                for u in range(max(1, t - 3), t):
                    if not prices[u]:
                        continue
                    c = costs[u, t][cohort]
                    c[0] += 1
                    c[1] += changed[t] > u
                    c[2] += fell[t] > u
                    c[3] += change > u
                    c[4] += drop > u
                    if now > cap:
                        continue
                    c[5] += drop > u
                    if high >= u:
                        need(changed[t] > u and fell[t] > u and change > u and drop > u)
                        c[6] += 1
                        c[9] += before > cap
                    if prices[u] > cap:
                        c[7] += 1
                        c[8] += high < u
                        c[10] += before > cap
    for inactive, present in costs.values():
        for i, n in enumerate(present):
            inactive[i] += n
    return {"target": target, "watches": watches, "active": active}, costs


def score(costs, slots):
    rows = [costs[pair] for pair in pairwise([1, *sorted(slots)])]
    return {
        name: dict(
            zip(FIELDS, map(sum, zip(*(r[i] for r in rows), strict=True)), strict=True)
        )
        for i, name in enumerate(SCOPES)
    }


def aggregate(shops, size=168):
    meta, costs = timeline(shops, size)
    pairs = {}
    for key, _, a, b in factor.paths.scenarios(size):
        pairs[key] = {"a": score(costs, a), "ab": score(costs, a | b)}
    return meta | {"pairs": pairs}


def check(doc):
    exact(sorted(doc), ["panels", "sources"])
    exact(doc["sources"], sources())
    ref = factor.read()["panels"]
    exact(sorted(doc["panels"]), sorted(ref))
    for year, panel in doc["panels"].items():
        old = ref[year]
        exact(sorted(panel), ["active", "pairs", "target", "watches"])
        exact(panel["target"], old["target"])
        exact(panel["watches"], old["meta"]["watches"])
        need(type(panel["active"]) is int and 0 < panel["active"] <= panel["target"])
        exact(sorted(panel["pairs"]), sorted(old["pairs"]))
        cache = {}
        for key, _, a, b in factor.paths.scenarios(168):
            pair = panel["pairs"][key]
            exact(sorted(pair), sorted(factor.LINKS))
            for link, slots in (("a", a), ("ab", a | b)):
                origin = old["pairs"][key][link]
                row = pair[link]
                exact(sorted(row), sorted(SCOPES))
                exact(cache.setdefault(frozenset(slots), row), row)
                for scope, values in row.items():
                    exact(sorted(values), sorted(FIELDS))
                    need(
                        all(
                            type(v) is int and 0 <= v <= row["all"][k]
                            for k, v in values.items()
                        )
                    )
                    watches = panel["watches"] if scope == "all" else panel["active"]
                    need(values["every"] <= watches * len(slots))
                    for mid in ("shop_drop", "sku_change"):
                        need(
                            values["every"]
                            >= values["shop_change"]
                            >= values[mid]
                            >= values["sku_drop"]
                            >= values["affordable"]
                            >= values["pending"]
                        )
                    need(values["html"] <= values["every"])
                    exact(values["pending"], origin["four"]["valid"])
                    exact(values["first"], origin["four"]["first"])
                    exact(values["html_first"], origin["html"]["first"])
                    exact(
                        values["html"] - values["unsupported"], origin["html"]["valid"]
                    )
                exact(row["all"]["unsupported"], origin["html"]["unsupported"])


def collect(panels=None):
    doc = {"sources": sources(), "panels": {}}
    for year in factor.retail.MEMBERS:
        _, shops = factor.retail.load(year) if panels is None else panels[year]
        doc["panels"][str(year)] = aggregate(shops)
    check(doc)
    return doc


def read():
    doc = factor.ceiling._read(FILE, PIN)
    check(doc)
    return doc


def summary(panel, width, link, scope):
    rows = [
        row[link][scope]
        for k, row in panel["pairs"].items()
        if k.startswith(str(width) + "_")
    ]
    n = len(rows)
    totals = {key: sum(r[key] for r in rows) for key in FIELDS}
    return {
        "n": n,
        "totals": totals,
        "missed": n * panel["target"] - totals["pending"],
        "html_missed": n * panel["target"] - totals["html"] + totals["unsupported"],
        "passed": {
            m: [
                sum(0 < r["pending"] * threshold <= r[m] for r in rows)
                for threshold in (10, 100)
            ]
            for m in METHODS[:-1]
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = read()
    if cli.parse_args().replay:
        exact(collect(), doc)
    for year, panel in doc["panels"].items():
        for width in (1, 2):
            for route in factor.LINKS:
                for scope in SCOPES:
                    print(
                        year, width, route, scope, summary(panel, width, route, scope)
                    )

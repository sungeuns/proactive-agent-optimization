"""Counterfactual ranking over archived public terms and five control carts.

Every permutation gets equal weight. No network, new quote, browser observation,
or delivery probability enters this calculation.
"""

import json
from collections import Counter
from hashlib import sha256
from itertools import permutations
from pathlib import Path
from typing import NamedTuple

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/zone-rank.json"
SOURCE = OUT.parent / "measured/zone.json"
PLAN = ROOT / "research/zone-plan.ko.md"
SOURCE_PIN = "2b5115d05ed7bfcc563d82125617e3065e08fb5940b048f2cb365ce215999912"
PIN = "449683434175373150f538620c5cffa47f3befa2472a80d8508db11d9f7871ca"
LINES = ("same", "high", "low", "free", "excluded", "only", "down", "up")
CODES = ("04524", "63122")
ORDER = ("A4", "A0", "A1", "A3", "A2")
RECORDED = ("prefer", "cheap", "flat", "html", "json", "all")
SEQUENTIAL = {f"stop{i}": i for i in range(1, 6)}
METHODS = (*RECORDED, "pooled", "fresh", *SEQUENTIAL, "rescue", "retry")
COLUMNS = (
    "requests",
    "eligible",
    "firstEligible",
    "top",
    "lower",
    "miss",
    "silent",
    "checks",
    "emptyChecks",
    "noCheck",
    "estimateExact",
    "estimateLow",
    "estimateHigh",
)


class Case(NamedTuple):
    prices: dict
    # Amounts and shipping charges. Control values come from separate carts.
    control: dict
    projections: dict


def offers(scene):
    """Read the exact archive templates. Reject mismatched terms between formats."""
    docs = scene["docs"]
    packet = json.loads(docs["json"])
    kind, scope, step, at, end, items, rates = packet
    require(
        [kind, scope, step, at, end]
        == ["zone-1", ["shop", "KR", "KRW", "winter"], 1, scene["at"], scene["end"]]
    )
    require([code for code, _, _ in rates] == ["63122", "default"])
    require(len(items) == 5 and {s for s, _ in items} == set(ORDER))
    parsed = {}
    for form, n in (("price", 0), ("flat", 1), ("html", 2)):
        body = docs[form]
        require(body.startswith("<pre>") and body.endswith("</pre>"))
        lines = body[5:-6].split("<br>")
        require(
            lines[:2]
            == [f"zone-1 shop KR KRW winter step 1 at {at} before {end}", "SKU Unit"]
        )
        require([row.split(" ") for row in lines[2:7]] == items)
        if n:
            require(lines[7] == "Postcode Fee FreeFrom")
            raw = [row.split(" ") for row in lines[8:]]
            require(
                raw == [[code, str(fee), str(limit)] for code, fee, limit in rates[-n:]]
            )
            parsed[form] = {code: (int(fee), int(limit)) for code, fee, limit in raw}
        else:
            require(len(lines) == 7)
    parsed["json"] = {code: (fee, limit) for code, fee, limit in rates}
    parsed["fresh"] = {
        code: (r["fee"], r["threshold"]) for code, r in scene["current"].items()
    }
    return {s: int(p) for s, p in items}, parsed


def quote(price, rule):
    fee, threshold = rule
    charge = 0 if price >= threshold else fee
    return price + charge, charge


def allowed(price, entry):
    total, fee = entry
    return 0 < price <= 98000 and 0 <= fee <= 6000 and price + fee == total <= 101000


def read_case(scene, code):
    prices, rates = offers(scene)
    require(code in CODES)
    old = {s: int(p) for s, p, _, _ in scene["original"][code]}
    require(all(price < old[s] == 110000 for s, price in prices.items()))
    controls = scene["truth"][code]
    control = {s: (int(total), int(fee)) for s, _, total, fee in controls}
    require(len(controls) == 5 and {s: int(p) for s, p, _, _ in controls} == prices)
    forecasts = {}
    for key, table in rates.items():
        rule = table.get(code, table["default"])
        forecasts[key] = {s: quote(p, rule) for s, p in prices.items()}
    require(forecasts["fresh"] == control)
    # Deliberately wrong policy. Only at the exceptional postcode would
    # mistaking the default for an alternative make two rules appear to match.
    forecasts["pooled"] = {
        s: min(forecasts["flat"][s], forecasts["json"][s]) for s in prices
    }
    return Case(prices, control, forecasts)


def valid_order(case, order):
    return [s for s in order if allowed(case.prices[s], case.control[s])]


def choose(case, order, method):
    require(
        method in METHODS
        and len(order) == len(case.prices)
        and set(order) == case.prices.keys()
    )
    eligible = [s for s in order if 0 < case.prices[s] <= 98000]
    if method in ("rescue", "retry"):
        # Post-hoc hypotheses with an explicit second permission. Never
        # substitute one SKU's fee for an independent cart on another SKU.
        regional = method == "retry"
        checked, chosen = choose(case, order, "json" if regional else "prefer")
        if not checked or len(eligible) < 2:
            return checked, chosen
        first = checked[0]
        if regional and case.projections["json"][first] == case.control[first]:
            return checked, chosen
        if chosen is None:
            next_item = min((s for s in eligible if s != first), key=case.prices.get)
        elif regional and first != eligible[0]:
            next_item = eligible[0]
        else:
            return checked, chosen
        checked.append(next_item)
        if allowed(case.prices[next_item], case.control[next_item]):
            chosen = next_item
        return checked, chosen
    if method == "cheap":
        eligible.sort(key=case.prices.get)
    if method in case.projections:
        eligible = [
            s for s in eligible if allowed(case.prices[s], case.projections[method][s])
        ]
    limit = SEQUENTIAL.get(method, len(order) if method == "all" else 1)
    checked = []
    choice = None
    for s in eligible[:limit]:
        checked.append(s)
        if allowed(case.prices[s], case.control[s]) and choice is None:
            choice = s
            if method in SEQUENTIAL:
                break
    return checked, choice


def score(case, order, method):
    checked, chosen = choose(case, order, method)
    correct = valid_order(case, order)
    row = dict.fromkeys(COLUMNS, 0)
    row["requests"] = 1
    row["eligible"] = int(bool(correct))
    row["firstEligible"] = int(order[0] in correct)
    row["noCheck"] = int(not checked)
    row["checks"] = len(checked)
    if not correct:
        require(chosen is None)
        row["silent"] = 1
        row["emptyChecks"] = len(checked)
    elif chosen is None:
        row["miss"] = 1
    else:
        require(chosen in checked and chosen in correct)
        row["top" if chosen == correct[0] else "lower"] = 1
    # A price-only document does not promise an amount including shipping.
    # Score the initial forecast only. A correction never retroactively
    # changes the price a user would have seen before verification.
    estimate = "json" if method == "retry" else method
    if checked and estimate in case.projections:
        s = checked[0]
        diff = case.projections[estimate][s][0] - case.control[s][0]
        row[
            "estimateExact"
            if diff == 0
            else "estimateLow"
            if diff < 0
            else "estimateHigh"
        ] = 1
    return row


def read_stores(data):
    sites = []
    for shop in data["stores"]:
        require(shop["orders"] == 0 and set(shop["cases"]) == set(LINES))
        cases = {}
        for name, scene in shop["cases"].items():
            for code in CODES:
                case = read_case(scene, code)
                cases[name, code] = case
                # Sanity-check reconstructed choices against every one of the
                # fixed-order paths. No measured exposure enters the replay.
                records = {
                    r["id"]: r for r in scene["screens"] if r["postcode"] == code
                }
                require(set(records) == set(RECORDED))
                for method, r in records.items():
                    checked, chosen = choose(case, ORDER, method)
                    require(checked == (r["check"] or {}).get("items", []))
                    result = r["display"]
                    if chosen is None:
                        require(result is None)
                    else:
                        require(
                            result["item"] == chosen
                            and int(result["total"]) == case.control[chosen][0]
                        )
        sites.append(cases)
    first, second = sites
    require(first == second)
    return first


def summarize(cases):
    # 16 unique (sale, postcode) cells. The two identical stores are
    # repetitions. Never multiply this table by two.
    panels = {
        "both": list(cases),
        **{code: [key for key in cases if key[1] == code] for code in CODES},
        "exceptionStable": [(n, CODES[1]) for n in LINES[:-2]],
        "exceptionDown": [("down", CODES[1])],
        "exceptionUp": [("up", CODES[1])],
    }
    orders = list(permutations(sorted(ORDER)))
    totals = {name: {} for name in panels}
    distribution = {}
    for method in METHODS:
        by_case = {k: Counter() for k in cases}
        hits = Counter()
        for order in orders:
            count = 0
            for k, case in cases.items():
                row = score(case, order, method)
                count += row["top"]
                by_case[k].update(row)
            hits[count] += 1
        distribution[method] = {str(k): v for k, v in sorted(hits.items())}
        for name, keys in panels.items():
            s = Counter()
            for k in keys:
                s.update(by_case[k])
            totals[name][method] = dict(s)
    return {
        "orders": len(orders),
        "uniquePairs": len(cases),
        "fixedTop": {
            m: sum(score(c, ORDER, m)["top"] for c in cases.values()) for m in METHODS
        },
        "topPerOrder": distribution,
        "panels": totals,
    }


def stress(cases):
    """Post-hoc recombination of four observed fee schedules at the same postcode."""
    samples = {
        key: cases[key, CODES[1]] for key in ("same", "high", "free", "excluded")
    }
    require(len({tuple(sorted(c.control.items())) for c in samples.values()}) == 4)
    methods = ["prefer", "cheap", "stop2", "rescue", "json", "retry", "fresh", "stop5"]
    # Cross only the published schedule and final control schedules, not
    # different buyers or regions. These combinations are not new observations.
    totals = {k: Counter() for k in methods}
    by_pair = {}
    for a, source in samples.items():
        require(source.projections["json"] == source.control)
        for b, final in samples.items():
            require(source.prices == final.prices)
            case = Case(
                source.prices,
                final.control,
                {"json": source.control, "fresh": final.control},
            )
            counts = {k: Counter() for k in methods}
            for order in permutations(sorted(ORDER)):
                for k in methods:
                    counts[k].update(score(case, order, k))
            for k in methods:
                totals[k].update(counts[k])
            by_pair[a + "-" + b] = [
                counts["json"]["top"],
                counts["retry"]["top"],
                counts["retry"]["eligible"],
            ]
    return {
        "scenarios": 16,
        "counts": {k: dict(r) for k, r in totals.items()},
        "topJsonThenRetryThenEligible": by_pair,
    }


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def calculate():
    require(digest(SOURCE) == SOURCE_PIN)
    data = json.loads(SOURCE.read_bytes(), object_pairs_hook=unique)
    require(digest(PLAN) == data["plan"])
    cases = read_stores(data)
    return {
        "source": SOURCE_PIN,
        "plan": data["plan"],
        "unit": "Static, equally weighted preference permutations. Cart counts are one-item checks. No delivery or screen timing.",
        **summarize(cases),
        "postHocCross": stress(cases),
    }


def main():
    require(digest(OUT) == PIN)
    result = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(result == calculate())
    print(
        "Recomputed all 120 preference orders for 16 distinct offer and region pairs."
    )


if __name__ == "__main__":
    main()

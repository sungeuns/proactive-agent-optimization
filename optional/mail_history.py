"""One-shot product thresholds vs current checkout checks on published unit prices."""

import argparse
import json
from calendar import monthrange
from collections import Counter
from functools import lru_cache
from itertools import product

from pao.core import require

from .basket_history import MONTHS as PREVIOUS
from .directory_history import ROOT, daily

RESULT = ROOT / "results/mail-history.json"
MONTHS = {
    "2026-11": PREVIOUS["2026-11"],
    "2025-07": "703c963b67a395aabf6949341d885513dc5491da292a6dc347aa26e6289b7a07",
    "2026-07": "2904d24f5b113751cf2dc58995e52779f137f4d9f4a65639acd1ec98ddfc15f5",
}
CASES = ("fixed", "switch", "brief", "cart", "free")
MODES = ("required", "optional")
SINGLE = ("any", "price95", "target")
POLICIES = SINGLE + (
    "rearm",
    "once_terms",
    "reset",
    "falls",
    "changes",
    "regional",
    "both",
    "delayed",
    "daily",
    "filtered",
)
COUNTS = (
    "checks",
    "no_opportunity_checks",
    "failed_first",
    "first",
    "found",
    "recovered",
)


def panel(month, digest=None):
    if digest is None:
        digest = MONTHS[month]
    length = monthrange(*map(int, month.split("-")))[1]
    count = 0
    stores = 0
    rows = {}
    for d, prices in enumerate(daily(month, digest, length), 1):
        count += sum(map(len, prices.values()))
        if d == 14:
            stores = len(prices)
            rows = {(s, i): [p] for s in prices for i, p in prices[s].items()}
        if 14 < d <= 30:
            for (s, i), line in rows.items():
                line.append(prices.get(s, {}).get(i, 0))
    require(rows and stores and all(len(line) == 17 for line in rows.values()))
    paths = Counter(tuple(line) for line in rows.values())
    return paths, {
        "sha256": digest,
        "source_rows": count,
        "sellers": stores,
        "enrolled": len(rows),
        "no_later_price": sum(n for line, n in paths.items() if not any(line[1:])),
        "full": sum(n for line, n in paths.items() if all(line)),
    }


def regime(case, day):
    """Synthetic free-shipping terms. A cart contribution does not change the item price."""
    if case == "cart" and day >= 23:
        return "credit"
    if case == "free":
        return "free"
    if case == "switch" and day >= 23 or case == "brief" and 23 <= day <= 24:
        return "before"
    return "after"


@lru_cache(maxsize=100000)
def total(p, rule, mode):
    discounted = p - p // 10
    threshold = 800 if rule == "credit" else 1000

    def delivery(amount):
        return 0 if rule == "free" or amount >= threshold else 200

    paid = discounted + delivery(p if rule == "before" else discounted)
    if mode == "required":
        return paid
    return min(paid, p + delivery(p))


@lru_cache(maxsize=100000)
def target(p, cap, rule, mode):
    """Largest feasible positive product target strictly below the last checked price."""
    top = 0
    for remaining in (cap, cap - 200):
        for endpoint in (remaining, remaining * 10 // 9):
            k = min(p - 1, endpoint)
            if k > top and total(k, rule, mode) <= cap:
                top = k
    return top


def walk(line, case, mode):
    """Plan online. The first eligible day and record-low oracle only score the result."""
    initial = line[0]
    base = regime(case, 14)
    cap = total(initial, base, mode) * 95 // 100
    level = target(initial, cap, base, mode)
    rearmed = reset = level
    still_waiting = True
    checks = {name: [] for name in POLICIES}
    wins = {}
    floor = prev = initial
    price_day = 14
    good, possible = [], []
    for day, p in enumerate(line[1:], 15):
        if not p:
            continue
        now = regime(case, day)
        ok = total(p, now, mode) <= cap
        # Missing intervals never supply a price. New observations after gaps wake a reader.
        changed = prev != p or day != price_day + 1
        terms = any(
            regime(case, j - 1) != regime(case, j)
            for j in range(price_day + 1, day + 1)
        )
        delayed = any(
            regime(case, j - 2) != regime(case, j - 1)
            for j in range(price_day + 1, day + 1)
        )
        triggers = {
            "any": p < initial,
            "price95": 100 * p <= 95 * initial,
            "target": p <= level,
            "rearm": p <= rearmed,
            "once_terms": terms or (p <= level and still_waiting),
            "reset": terms or p <= reset,
            "falls": p < prev,
            "changes": changed,
            "regional": changed or (case != "cart" and terms),
            "both": changed or terms,
            "delayed": changed or delayed,
            "daily": True,
            "filtered": ok,
        }
        if p <= level:
            still_waiting = False
        for name, fired in triggers.items():
            if not fired or name in wins or (name in SINGLE and checks[name]):
                continue
            checks[name].append(day)
            if ok:
                wins[name] = day
            elif name == "rearm":
                rearmed = target(p, cap, now, mode)
            elif name == "reset":
                reset = target(p, cap, now, mode)
        if ok:
            good.append(day)
            if p < floor:
                possible.append(day)
        floor = min(p, floor)
        price_day, prev = day, p
    return good, possible, checks, wins


def score(paths, case, mode):
    n = eligible = first_bound = eventual_bound = only = complete = complete_bound = 0
    sums = {name: [0] * len(COUNTS) for name in POLICIES}
    for line, weight in paths.items():
        n += weight
        good, possible, checks, wins = walk(line, case, mode)
        first = good[0] if good else -1
        ceiling = first in possible
        eligible += weight * bool(good)
        first_bound += weight * ceiling
        eventual_bound += weight * bool(possible)
        only += weight * (len(good) == 1)
        if all(line):
            complete += weight * bool(good)
            complete_bound += weight * ceiling
        for name, row in sums.items():
            events, win = checks[name], wins.get(name, 0)
            attempts = len(events)
            if name in SINGLE or name == "rearm":
                require(not win or win in possible)
            row[0] += weight * attempts
            row[1] += 0 if good else weight * attempts
            row[2] += weight * bool(attempts and events[0] != win)
            row[3] += weight * (win == first)
            row[4] += weight * bool(win)
            row[5] += weight * bool(win and attempts > 1)
    return {
        "watches": n,
        "eligible": eligible,
        "single_day": only,
        "first_bound": first_bound,
        "eventual_bound": eventual_bound,
        "full_eligible": complete,
        "full_first_bound": complete_bound,
        "results": {
            name: dict(zip(COUNTS, row, strict=True)) for name, row in sums.items()
        },
    }


def run(month):
    paths, meta = panel(month)
    print(month, meta, flush=True)
    return meta | {
        "cases": {
            mode + "-" + case: score(paths, case, mode)
            for mode, case in product(MODES, CASES)
        }
    }


def verify(data):
    require(set(data) == set(MONTHS))
    for month, obj in data.items():
        require(obj["sha256"] == MONTHS[month])
        n = obj["enrolled"]
        require(0 < obj["sellers"] <= n <= obj["source_rows"])
        require(0 <= obj["full"] <= n - obj["no_later_price"])
        cases = obj["cases"]
        require(set(cases) == {m + "-" + c for m, c in product(MODES, CASES)})
        for mode, c in product(MODES, CASES):
            r = cases[mode + "-" + c]
            e = r["eligible"]
            require(
                0
                <= r["first_bound"]
                <= r["eventual_bound"]
                <= e
                <= n - obj["no_later_price"]
            )
            require(
                0 <= r["full_first_bound"] <= min(r["full_eligible"], r["first_bound"])
            )
            require(0 <= r["full_eligible"] <= min(e, obj["full"]))
            require(r["watches"] == n and 0 <= r["single_day"] <= e)
            arms = r["results"]
            require(set(arms) == set(POLICIES))
            for name, row in arms.items():
                require(
                    set(row) == set(COUNTS)
                    and all(type(v) is int and v >= 0 for v in row.values())
                )
                hits = row["found"]
                require(row["first"] <= hits <= e)
                require(hits + row["no_opportunity_checks"] <= row["checks"] <= 16 * n)
                require(row["recovered"] <= min(hits, row["failed_first"]))
                require(row["failed_first"] + hits <= row["checks"])
                if name in SINGLE:
                    require(
                        row["recovered"] == 0
                        and row["failed_first"] + hits == row["checks"] <= n
                    )
                if name in SINGLE or name == "rearm":
                    require(
                        row["first"] <= r["first_bound"] and hits <= r["eventual_bound"]
                    )
                if name in {"daily", "filtered", "both"}:
                    require(row["first"] == e)
            require(arms["filtered"]["checks"] == e)
            require(
                arms["regional"] == arms["changes"]
                if c == "cart"
                else arms["regional"] == arms["both"]
            )
            if c in {"fixed", "free"}:
                require(
                    arms["once_terms"] == arms["target"]
                    and arms["rearm"] == arms["reset"]
                )
            if c == "free":
                require(arms["target"] == arms["filtered"] and r["first_bound"] == e)
        if month == "2026-11":
            require(cases["optional-fixed"]["eligible"] == 15106)
            require(cases["optional-switch"]["eligible"] == 17276)


def canonical(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--replay", action="store_true")
    p.add_argument("--measure", action="store_true")
    args = p.parse_args()
    data = (
        {m: run(m) for m in MONTHS}
        if args.measure or args.replay
        else json.loads(RESULT.read_bytes())
    )
    verify(data)
    raw = canonical(data)
    if args.measure:
        with RESULT.open("xb") as out:
            out.write(raw)
    require(raw == RESULT.read_bytes())
    print("Verified 3 panels, 30 watch scenarios, 390 policy aggregates.")

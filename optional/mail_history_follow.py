"""Post-hoc comparisons with conditional fallback and published regional terms."""

import argparse
import json
from collections import Counter
from functools import lru_cache
from itertools import product

from pao.core import require

from . import mail_history as run

RESULT = run.RESULT.with_name("mail-history-follow.json")
POLICIES = (
    "daily",
    "reset",
    "trim",
    "fallback",
    "late",
    "lost",
    "weekly",
    "public",
    "slow",
    "frozen",
)
MEASURES = (
    "checks",
    "unobserved",
    "registrations",
    "messages",
    "dropped",
    "product_updates",
    "term_updates",
    "first",
    "found",
)
PUBLIC = ("public", "slow", "frozen")


@lru_cache(maxsize=100000)
def highest(cap, rule, mode):
    # Every payable price is at least ceil(p * 9/10). One above its inverse is sufficient.
    return run.target(cap * 10 // 9 + 1, cap, rule, mode)


def entries(line, case, mode):
    initial = line[0]
    cap = run.total(initial, run.regime(case, 14), mode) * 95 // 100
    first = run.target(initial, cap, run.regime(case, 14), mode)
    days = []
    for day, p in enumerate(line[1:], 15):
        rule = run.regime(case, day)
        eligible = bool(p and run.total(p, rule, mode) <= cap)
        days.append((day, p, rule, eligible))
    return cap, first, days


def walk(initial, cap, first, days, mode, name):
    """Counts start after approval. No seller-to-customer transaction takes place."""
    reads = missing = registrations = messages = dropped = prices = updates = 0
    public = name in PUBLIC
    pending = False
    price = initial
    known = previous_rule = days[0][2]
    # The policy at registration is also effective on day 15 in every planned scenario.
    limit = first
    armed = not public and name != "daily" and limit > 0
    registrations = int(armed)
    for day, p, rule, eligible in days:
        latest = (
            previous_rule
            if name in ("slow", "late")
            else known
            if name == "frozen"
            else rule
        )
        changed = known != latest
        known, previous_rule = latest, rule
        updates += int(changed and name != "daily")
        pending |= changed
        renew = False
        if public:
            # A locally available basket change is a separate term update, not a public price.
            moved = bool(p and price != p)
            price = p
            prices += int(moved)
            if not p or not (pending or moved):
                continue
            pending = False
            if run.total(p, known, mode) > cap:
                continue
        elif name != "daily":
            # Only the seller knows the current item price when deciding to emit a message.
            signal = bool(armed and p and p <= limit)
            if signal:
                armed = False
                messages += 1
                if name in ("lost", "weekly") and messages == 1:
                    dropped += 1
                    signal = False
            extra = highest(cap, known, mode) > limit
            renew = name == "weekly" and day in (21, 28)
            fallback = (
                pending
                if name == "reset"
                else pending and extra
                if name == "trim"
                else extra
            )
            if not (renew or fallback or signal):
                continue
            if p:
                pending = False
        reads += 1
        if not p:
            missing += 1
            continue
        if eligible:
            return (
                reads,
                missing,
                registrations,
                messages,
                dropped,
                prices,
                updates,
                day,
            )
        if not public and name != "daily":
            new = run.target(p, cap, known, mode)
            # Under a lost signal the agent still believes the old registration is active.
            if new != limit or signal or renew:
                limit = new
                armed = new > 0
                registrations += int(armed)
    return reads, missing, registrations, messages, dropped, prices, updates, 0


def score(paths, case, mode):
    sums = {method: [0] * len(MEASURES) for method in POLICIES}
    seen = Counter()
    for line, n in paths.items():
        cap, first, days = entries(line, case, mode)
        earliest = next((d for d, _, _, ok in days if ok), -1)
        if earliest > 0:
            seen["eligible"] += n
        for method, row in sums.items():
            *cost, day = walk(line[0], cap, first, days, mode, method)
            for j, c in enumerate(cost):
                row[j] += c * n
            row[-2] += n * (day == earliest)
            row[-1] += n * bool(day)
    return {
        "eligible": seen["eligible"],
        "results": {
            method: dict(zip(MEASURES, row, strict=True))
            for method, row in sums.items()
        },
    }


def measure(month):
    paths, meta = run.panel(month)
    print(month, meta["source_rows"], flush=True)
    return {
        mode + "-" + case: score(paths, case, mode)
        for mode, case in product(run.MODES, run.CASES)
    }


def verify(data):
    baseline = json.loads(run.RESULT.read_bytes())
    run.verify(baseline)
    require(set(data) == set(baseline))
    for month, rows in data.items():
        watches = baseline[month]["enrolled"]
        cases = baseline[month]["cases"]
        require(set(rows) == set(cases))
        for case, stats in rows.items():
            e = stats["eligible"]
            require(
                e == cases[case]["eligible"] and set(stats["results"]) == set(POLICIES)
            )
            for method, row in stats["results"].items():
                require(
                    set(row) == set(MEASURES)
                    and all(type(v) is int and v >= 0 for v in row.values())
                )
                require(row["first"] <= row["found"] <= e)
                require(
                    row["found"]
                    <= row["checks"] - row["unobserved"]
                    <= row["checks"]
                    <= 16 * watches
                )
                require(
                    row["dropped"]
                    <= row["messages"]
                    <= row["registrations"]
                    <= 17 * watches
                )
                if method not in ("lost", "weekly"):
                    require(not row["dropped"])
                if method in PUBLIC:
                    require(not row["registrations"] and not row["unobserved"])
                else:
                    require(not row["product_updates"])
                if method in ("public", "fallback", "daily"):
                    require(row["first"] == e)
                if method == "public":
                    require(row["checks"] == e)
                if method in ("reset", "daily"):
                    previous = cases[case]["results"][method]
                    require(
                        row["first"] == previous["first"]
                        and row["found"] == previous["found"]
                    )
                    require(row["checks"] - row["unobserved"] == previous["checks"])
                if method == "frozen" and case.endswith("-fixed"):
                    require(row["checks"] == e)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    p.add_argument("--replay", action="store_true")
    a = p.parse_args()
    data = (
        {m: measure(m) for m in run.MONTHS}
        if a.measure or a.replay
        else json.loads(RESULT.read_bytes())
    )
    verify(data)
    raw = run.canonical(data)
    if a.measure:
        with RESULT.open("xb") as f:
            f.write(raw)
    require(raw == RESULT.read_bytes())
    print("Verified 300 conditional comparisons.")

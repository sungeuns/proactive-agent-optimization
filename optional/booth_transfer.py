"""Request accounting with symmetric one- or three-request guest quotes."""

import argparse
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path

from tools.sale_times import require, unique

from . import sieve_transfer as sieve
from .fold import digest

old = sieve.old
OUT = sieve.OUT.with_name("booth-transfer.json")
PLAN = sieve.PLAN.with_name("booth-transfer-plan.ko.md")
PIN = "9b102192dcfc8a4869259eb45bab92c7501e94c99ca69d163395980745cedcff"
MARKDOWNS = (0, 5, 10, 15, 20)
RATES = sieve.RATES
RULES = sieve.RULES
RETIREMENTS = ("keep", "inline", "separate")
FIELDS = (
    "users",
    "pairs",
    "reads",
    "learn",
    "first",
    "second",
    "posts",
    "carts",
    "attempts",
    "bundles",
    "retained",
    "after_first",
    "receipts",
    "recovered",
    "false_misses",
)


def adjust(slots, markdown):
    return [
        {k: p * (100 - markdown) // 100 if 28 <= t < 56 else p for k, p in row.items()}
        for t, row in enumerate(slots)
    ]


def delivery(users, books, issued, ticks):
    """Buyer-only replay. Charges are per user and tick, quotes per single item."""
    result = dict.fromkeys(FIELDS, 0)
    result["users"] = len(users)
    for watches in users:
        all_times, retained, receipts = set(), set(), set()
        end = 0
        for sku, cap, _ in watches:
            due = [t for t, _, _, price, *_ in books[sku] if price <= cap]
            first = due[0] if due else ticks
            end = max(end, min(first + 1, ticks))
            # Each failed candidate incurs a quote only once per product and
            # tariff within the current registration. Success is billed below.
            learned = {
                version
                for t, floor, version, *_ in books[sku]
                if t < first and floor <= cap
            }
            result["learn"] += len(learned)
            result["pairs"] += 1
            result["first"] += bool(due)
            result["second"] += len(due) > 1
            notices = issued[sku]
            require(all(t in notices for t in due[:2]))
            result["attempts"] += len(notices)
            all_times.update(notices)
            until_success = {t for t in notices if t <= first}
            retained.update(until_success)
            result["retained"] += len(until_success)
            if due:
                receipts.add(first)
                # Lose every first eligible publication. A confirmed display
                # would leave the subscription live. An optimistic receipt
                # suppresses every remaining tick for this registration.
                next_due = next((t for t in due[1:] if t in notices), None)
                if next_due is not None:
                    require(next_due == due[1] and next_due not in until_success)
                    result["recovered"] += 1
                    result["false_misses"] += 1
        result["reads"] += end
        result["bundles"] += len(all_times)
        result["after_first"] += len(retained)
        result["receipts"] += len(receipts)
    return result


def sample(users, daily, slots, free):
    watched = {k for watches in users for k, _, _ in watches}
    highs = {k: v[0] for k, v in old.anchor.anchors(daily, watched).items()}
    books = {k: old.basis.announcements(slots, k, k in free, 0, 1) for k in watched}
    answer = {(row[0], k): row[3] for k, book in books.items() for row in book}
    observations = [
        (t, k, p)
        for t, slot in enumerate(slots)
        for k, p in slot.items()
        if k in watched and p
    ]
    oracle = {k: old.schedules(book, highs[k]) for k, book in books.items()}
    result = {}
    for rule in RULES:
        issued, seller = sieve.schedule(
            observations, highs, rule, "sku_shipping", lambda t, k: answer[t, k], free
        )
        target = {k: rules[rule] for k, rules in oracle.items()}
        require(
            issued
            == {(t, k): answer[t, k] for k, times in target.items() for t in times}
        )
        counts = delivery(users, books, target, len(slots))
        counts.update(posts=len(issued), carts=seller["carts"])
        result[rule] = counts
    return result


def window(panel):
    people, daily, slots = panel
    cohort = old.enroll(people, daily)
    free = {
        k
        for _, watches in cohort
        for k, _, _ in watches
        if old.pool.assignment("unsignalled-products", k)[0] < 5
    }
    data = {}
    for markdown in MARKDOWNS:
        path = adjust(slots, markdown)
        data[str(markdown)] = {
            str(rate): sample(
                [w for draw, w in cohort if draw < rate], daily, path, free
            )
            for rate in RATES
        }
    return data


def sources():
    return {
        p.name: digest(p)
        for p in (
            PLAN,
            sieve.OUT,
            old.OUT,
            Path(sieve.__file__),
            Path(old.__file__),
            Path(old.basis.__file__),
        )
    }


def build(path):
    panels, counts = old.panels(path)
    return {
        "source": old.SHA,
        "sources": sources(),
        "data": counts,
        "windows": {date: window(panel) for date, panel in panels.items()},
    }


def totals(data, markdown=10, rate=10, rule="drop2", date=None):
    dates = (date,) if date is not None else data["windows"]
    counts = Counter()
    for key in dates:
        counts.update(data["windows"][key][str(markdown)][str(rate)][rule])
    return counts


def costs(counts, retirement="keep", fallback=0, *, free_learning=False):
    """Equal fallback share for every role. None indicates an unattainable 10x."""
    fraction = Fraction(str(fallback))
    require(0 <= fraction <= 1 and retirement in RETIREMENTS)
    n = counts
    p_fixed = n["users"] + n["reads"]
    e_fixed = n["users"] + (n["bundles"] if retirement == "keep" else n["after_first"])
    if retirement == "separate":
        e_fixed += n["receipts"]
    pq = n["first"] + (0 if free_learning else n["learn"])
    eq = n["first"] + n["carts"]
    quote = 1 + 2 * fraction
    poll, publish = p_fixed + quote * pq, e_fixed + quote * eq
    slack = poll - 10 * publish
    at_one = p_fixed + pq - 10 * (e_fixed + eq)
    penalty = 2 * (10 * eq - pq)
    if at_one >= penalty:
        limit = Fraction(1)
    elif at_one < 0:
        limit = None
    else:
        limit = Fraction(at_one, penalty)
    return {
        "poll": poll,
        "publish": publish,
        "slack": slack,
        "max_fallback": limit,
        "extra": slack // 10 if slack >= 0 else None,
        "common": slack // 9 if slack >= 0 else None,
    }


def check(data):
    stow, reference = old.load(), sieve.load()
    require(data["sources"] == sources() and data["source"] == old.SHA)
    require(data["data"] == reference["data"])
    require(set(data["windows"]) == set(reference["windows"]))
    for date, window_data in data["windows"].items():
        require(set(window_data) == set(map(str, MARKDOWNS)))
        for markdown, group in window_data.items():
            require(set(group) == set(map(str, RATES)))
            for rate, methods in group.items():
                require(set(methods) == set(RULES))
                enrolled = stow["windows"][date]["observed"][rate]["counts"]
                for rule, c in methods.items():
                    require(
                        set(c) == set(FIELDS)
                        and all(type(v) is int and v >= 0 for v in c.values())
                    )
                    require(
                        c["users"] == enrolled["users"]
                        and c["pairs"] == enrolled["pairs"]
                    )
                    require(c["users"] <= c["reads"] <= c["users"] * old.TICKS)
                    require(c["receipts"] <= c["first"] <= c["pairs"])
                    require(
                        c["receipts"]
                        <= c["after_first"]
                        <= c["bundles"]
                        <= c["attempts"]
                    )
                    require(c["first"] <= c["retained"] <= c["attempts"])
                    require(
                        c["after_first"] <= c["retained"]
                        and c["posts"] <= c["attempts"]
                    )
                    require(
                        c["recovered"] == c["false_misses"] == c["second"] <= c["first"]
                    )
                    for k in ("reads", "learn", "first", "second", "receipts"):
                        require(c[k] == methods["drop2"][k])
                    if markdown not in ("0", "10"):
                        continue
                    scenario = "observed" if markdown == "0" else "markdown"
                    base = stow["windows"][date][scenario][rate]["counts"]
                    previous = reference["windows"][date][scenario][rate][rule]
                    require(
                        c["reads"] == base["read_bundles"]
                        and c["learn"] == base["learn"]
                    )
                    require(all(c[k] == v for k, v in previous["watch"].items()))
                    for k in ("carts", "posts"):
                        require(c[k] == previous["policies"]["sku_shipping"][k])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def report(data):
    for markdown in MARKDOWNS:
        for rate in RATES:
            for rule in RULES:
                counts = totals(data, markdown, rate, rule)
                for mode in RETIREMENTS:
                    c = costs(counts, mode)
                    cells = [
                        costs(totals(data, markdown, rate, rule, d), mode)
                        for d in data["windows"]
                    ]
                    limits = [x["max_fallback"] for x in cells]
                    tight = min(cells, key=lambda x: x["slack"])
                    private = [
                        costs(
                            totals(data, markdown, rate, rule, d),
                            mode,
                            free_learning=True,
                        )
                        for d in data["windows"]
                    ]
                    print(
                        markdown,
                        rate,
                        rule,
                        mode,
                        c["poll"],
                        c["publish"],
                        f"{float(c['poll'] / c['publish']):.3f}",
                        "pass",
                        sum(x["slack"] >= 0 for x in cells),
                        "min",
                        f"{min(float(x['poll'] / x['publish']) for x in cells):.3f}",
                        "fallback",
                        "-" if None in limits else str(min(limits)),
                        "extra/common",
                        tight["extra"],
                        tight["common"],
                        "free-learning-min",
                        f"{min(float(x['poll'] / x['publish']) for x in private):.3f}",
                        "3-request",
                        costs(counts, mode, 1)["poll"],
                        costs(counts, mode, 1)["publish"],
                    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electronics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.electronics:
        require(build(args.electronics) == data)
    report(data)


if __name__ == "__main__":
    main()

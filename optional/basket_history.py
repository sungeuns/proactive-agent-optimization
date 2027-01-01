"""Replay public unit prices with synthetic coupon and shipping choices. No live carts."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from .directory_history import ROOT, SOURCES
from .directory_transfer import PIN

RESULT = ROOT / "results/basket-history.json"
MONTHS = {
    "2025-10": PIN["2025-10"],
    "2026-11": "254a8d5f5ffba19cfe6dd5547eb0410e725f253fc22e1b8951cf73265617f1f8",
}
LIMITS = (1, 3)
METHODS = (
    "price_only",
    "down",
    "changed",
    "coupon",
    "plain",
    "frozen",
    "delayed",
    "current",
)
DIRECTIONS = ("gap", "up", "same", "down")
RULES = (
    (1000, False),
    (1000, True),
    (500, False),
    (500, True),
    (2000, False),
    (2000, True),
    (0, False),
)
END = 16
SWITCH = 9  # 14th plus nine days = 23rd


def demand(ok):
    if not ok:
        raise ValueError("Basket history invariant violated")


def load(path, month):
    demand(hashlib.sha256(path.read_bytes()).hexdigest() == MONTHS[month])
    inventory = defaultdict(dict)
    days = Counter()
    gaps = Counter()
    prev = 0
    with path.open(encoding="utf-8-sig") as src:
        reader = csv.reader(src)
        demand(next(reader) == ["date", "premise_code", "item_code", "price"])
        for stamp, s, i, price in reader:
            day = int(stamp[-2:])
            demand(stamp == f"{month}-{day:02}" and prev <= day <= 31)
            prev = day
            days[day] += 1
            if not 14 <= day <= 30:
                continue
            if day == 14:
                demand(i not in inventory[s])
                line = inventory[s][i] = [0] * (END + 1)
            elif not (line := inventory.get(s, {}).get(i)):
                continue
            value = Decimal(price) * 100
            demand(value == int(value) > 0 and not line[day - 14])
            line[day - 14] = int(value)
    demand(set(range(14, 31)) <= days.keys())
    shops = []
    for watches in inventory.values():
        groups = Counter(tuple(line) for line in watches.values())
        shops.append(groups)
        for path_, count in groups.items():
            gaps[path_.count(0)] += count
    return shops, {
        "source_rows": sum(days.values()),
        "observed_on_14th": days[14],
        "sellers": len(shops),
        "missing_days": dict(sorted(gaps.items())),
    }


@lru_cache(maxsize=100000)
def quotes(price, threshold, before):
    """Prices and charges in sen. Ties are settled without a coupon."""
    net = price - price // 10
    fee = threshold // 5
    plain = price + (fee if price < threshold else 0)
    applied = net + (fee if (price if before else net) < threshold else 0)
    return plain, applied


def cheaper(pair):
    return int(pair[1] < pair[0])


def classify(previous, price):
    return (
        "gap"
        if previous == 0
        else "up"
        if price > previous
        else "down"
        if price < previous
        else "same"
    )


def walk(line, threshold, drift):
    """Each method observes only today's prices, prior public state and its own quotes."""
    cap = min(quotes(line[0], threshold, False)) * 95 // 100
    first = 0
    public_until = END
    direct = 0
    direction = "none"
    route = "none"
    higher = False
    # A capped watch stops on its first success or when the last attempt is spent.
    attempts = [0] * len(METHODS)
    wins = [0] * len(METHODS)
    cutoff = [END] * len(METHODS)
    one = [END] * len(METHODS)
    for t, p in enumerate(line[1:], 1):
        if not p:
            continue
        prior = line[t - 1]
        after_switch = drift and t >= SWITCH
        truth = quotes(p, threshold, after_switch)
        best = cheaper(truth)
        ok = truth[best] <= cap
        if not first:
            direct += 2
            if ok:
                first = t
                public_until = t
                direction = classify(prior, p)
                route = "either" if max(truth) <= cap else "coupon" if best else "plain"
                higher = p >= line[0]
        old = quotes(p, threshold, False)
        old_best = cheaper(old)
        stale = old_best if old[old_best] <= cap else None
        live = best if ok else None
        # Last three are equivalent to a published rule interpreted locally.
        selections = (
            1 if p - p // 10 <= cap else None,
            live if p < prior else None,
            live if p != prior else None,
            1 if truth[1] <= cap else None,
            0 if truth[0] <= cap else None,
            stale,
            stale if drift and t == SWITCH else live,
            live,
        )
        for j, choice in enumerate(selections):
            if choice is None or wins[j] or attempts[j] >= 3:
                continue
            attempts[j] += 1
            if attempts[j] == 1:
                one[j] = t
            if truth[choice] <= cap:
                wins[j] = t
            if wins[j] or attempts[j] == 3:
                cutoff[j] = t
    return (
        first,
        direction,
        route,
        higher,
        direct,
        public_until,
        tuple(zip(attempts, wins, one, cutoff, strict=True)),
    )


def score(shops, threshold, drift):
    total = Counter()
    by_route = Counter()
    methods = {(method, limit): Counter() for method in METHODS for limit in LIMITS}
    cache = {}
    for paths in shops:
        grouped = {k: [0] * END for k in [*methods, "full"]}
        enrolled = sum(paths.values())
        total["registration_batches"] += (enrolled + 99) // 100
        total["initial_pairs"] += enrolled
        for line, mult in paths.items():
            if line not in cache:
                cache[line] = walk(line, threshold, drift)
            first, direction, route, higher, direct, until, results = cache[line]
            total["first"] += int(bool(first)) * mult
            total[direction] += mult
            total["at_least_initial"] += int(higher) * mult
            total["full_pair_quotes"] += direct * mult
            grouped["full"][until - 1] += mult
            by_route[route] += mult
            for method, (n, t, one, end) in zip(METHODS, results, strict=True):
                for limit, stop in ((1, one), (3, end)):
                    row = methods[method, limit]
                    seen = n <= limit and bool(t)
                    row["quotes"] += min(n, limit) * mult
                    row["found"] += seen * mult
                    row["first"] += (seen and t == first) * mult
                    grouped[method, limit][stop - 1] += mult
        for key, stops in grouped.items():
            active = enrolled
            count = 0
            for due in stops:
                count += (active + 99) // 100
                active -= due
            demand(not active)
            if key == "full":
                total["full_joint_batches"] += count
            else:
                methods[key]["public"] += count
    return {
        "totals": dict(total),
        "route": dict(by_route),
        "methods": {name: [dict(methods[name, k]) for k in LIMITS] for name in METHODS},
    }


def key(threshold, drift):
    return str(threshold) + ("-drift" if drift else "-fixed")


ORIGINAL = "2f5e2e60aecbfe3b6e2dc38d1e38d1e817cf72ba467236be69d9a44022716c7e"


def schedule(line, threshold, spacing):
    """Without the switch date, reserve one quote for the old rule, try up to two exceptions."""
    cap = min(quotes(line[0], threshold, False)) * 95 // 100
    probes = []
    for t, p in enumerate(line[1:], 1):
        if not p:
            continue
        old = quotes(p, threshold, False)
        if min(old) <= cap:
            probes.append((t, True))
            break
        if (
            len(probes) < 2
            and (not probes or t - probes[-1][0] >= spacing)
            and quotes(p, threshold, True)[1] <= cap
        ):
            probes.append((t, False))
    return probes


def sensitivity(shops):
    matrix = {
        d: {k: Counter() for k in ("frozen", "next", "week", "current")}
        for d in range(1, END + 2)
    }
    unique = Counter()
    for shop in shops:
        unique.update(shop)
    for line, mult in unique.items():
        schedules = {
            k: schedule(line, 1000, gap) for k, gap in [("next", 1), ("week", 7)]
        }
        frozen = next((t for t, certain in schedules["next"] if certain), 0)
        cap = min(quotes(line[0], 1000, False)) * 95 // 100
        possible = [
            t
            for t, p in enumerate(line)
            if t and p and min(quotes(p, 1000, True)) <= cap
        ]
        if not possible:
            continue
        for day, policies in matrix.items():
            first = next((t for t in possible if t >= day or t == frozen), 0)
            for method, c in policies.items():
                if method in schedules:
                    n = win = 0
                    for n, (t, certain) in enumerate(schedules[method], 1):
                        if certain or t >= day:
                            win = t
                            break
                else:
                    win = first if method == "current" else frozen
                    n = int(bool(win))
                c["first"] += int(bool(win) and win == first) * mult
                c["found"] += int(bool(win)) * mult
                c["quotes"] += n * mult
    return matrix


def canonical(report):
    return (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()


def evaluate(month, path):
    shops, panel = load(path, month)
    panel["sha256"] = MONTHS[month]
    panel["cases"] = {key(b, d): score(shops, b, d) for b, d in RULES}
    panel["follow"] = sensitivity(shops)
    return panel


def verify(report):
    demand(report.keys() == MONTHS.keys())
    old = {m: {k: v for k, v in d.items() if k != "follow"} for m, d in report.items()}
    for d in old.values():
        d["missing_days"] = {int(k): v for k, v in d["missing_days"].items()}
    demand(hashlib.sha256(canonical(old)).hexdigest() == ORIGINAL)
    for panel in report.values():
        follow = {int(t): v for t, v in panel["follow"].items()}
        demand(set(follow) == set(range(1, END + 2)))
        for day, c in follow.items():
            for r in c.values():
                demand(
                    c["frozen"]["first"]
                    <= r["first"]
                    <= r["found"]
                    <= c["current"]["first"]
                )
                demand(r["found"] <= r["quotes"] <= 3 * panel["observed_on_14th"])
            if day in (SWITCH, END + 1):
                orig = panel["cases"][key(1000, day == SWITCH)]["methods"]
                for method in ("frozen", "current"):
                    demand(
                        c[method]
                        == {k: v for k, v in orig[method][0].items() if k != "public"}
                    )
    for month, panel in report.items():
        demand(
            panel["sha256"] == MONTHS[month]
            and panel["source_rows"] > panel["observed_on_14th"] > 0
            and panel["sellers"] > 0
        )
        demand(sum(panel["missing_days"].values()) == panel["observed_on_14th"])
        demand(set(panel["cases"]) == {key(b, d) for b, d in RULES})
        for label, case in panel["cases"].items():
            v = Counter(case["totals"])
            n = v["initial_pairs"]
            demand(
                v["first"] == sum(v[d] for d in DIRECTIONS)
                and v["none"] + v["first"] == n == panel["observed_on_14th"]
            )
            demand(
                sum(case["route"].values()) == n and case["route"]["none"] == v["none"]
            )
            demand(
                v["first"] <= v["full_pair_quotes"]
                and v["at_least_initial"] <= v["first"]
                and v["full_joint_batches"] >= v["registration_batches"]
            )
            for method in METHODS:
                a, b = case["methods"][method]
                for cap, row in zip(LIMITS, (a, b), strict=True):
                    demand(
                        0 <= row["first"] <= row["found"] <= v["first"]
                        and row["found"] <= row["quotes"] <= n * cap
                    )
                    demand(
                        v["registration_batches"]
                        <= row["public"]
                        <= END * v["registration_batches"]
                    )
                demand(a["first"] <= b["first"] and a["found"] <= b["found"])
            demand(
                case["methods"]["current"][0]
                == case["methods"]["current"][1]
                == {
                    "first": v["first"],
                    "found": v["first"],
                    "quotes": v["first"],
                    "public": v["full_joint_batches"],
                }
            )
            demand(case["methods"]["down"][0]["first"] == v["down"])
            demand(case["methods"]["changed"][0]["first"] == v["first"] - v["same"])
            if label.endswith("-fixed"):
                demand(
                    v["same"] == 0
                    and case["methods"]["frozen"] == case["methods"]["current"]
                )
            if label == "0-fixed":
                demand(v["up"] == v["at_least_initial"] == 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--save", action="store_true")
    parser.add_argument(
        "--november", type=Path, default=SOURCES / "pricecatcher_2026-11.csv"
    )
    args = parser.parse_args()
    if args.replay:
        report = {
            m: evaluate(
                m,
                args.november if m == "2026-11" else SOURCES / f"pricecatcher_{m}.csv",
            )
            for m in MONTHS
        }
        verify(report)
        blob = canonical(report)
        if args.save:
            with RESULT.open("xb") as dest:
                dest.write(blob)
        else:
            demand(blob == RESULT.read_bytes())
    else:
        demand(not args.save)
        report = json.loads(RESULT.read_bytes())
        verify(report)
    for month, panel in report.items():
        print(month, panel["source_rows"], panel["observed_on_14th"])
        for name, row in panel["cases"].items():
            print(name, row["totals"])


if __name__ == "__main__":
    main()

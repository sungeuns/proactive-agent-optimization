"""Aggregate-only replay of one explicitly saved product per watch. No HTTP or notifications."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from multiprocessing import get_context
from pathlib import Path

from optional import pool_interest as p
from optional.stream_interest import SLOTS, merge

OUT = p.REPORT.with_name("next-interest.json")
CUTS = (5, 10, 20, 30)
GROUPS = ("return-1", "return-10", "return-100", "last-10")
FEEDS = ("changes", "low", "tiers")
SOURCES = {
    "nov": p.SOURCES["cosmetics_november"],
    "oct": p.SOURCES["cosmetics"],
    "dec": (
        "cosmetics/2019-Dec.csv.gz",
        "f1be98b6d204c6500a873c0889efc05a063d8804e3e096309305f1b609aa2665",
        "2019-12-01",
        "2019-12-31",
    ),
    "jan": (
        "cosmetics/2020-Jan.csv.gz",
        "21c81f5405cc9a8b5b07a35e14640bd799107832076216dcc835d18b057de055",
        "2020-01-01",
        "2020-01-31",
    ),
    "feb": (
        "cosmetics/2020-Feb.csv.gz",
        "c87fb67bba9a4fe9937267d1d9fea83696c1106954a47efc684c866acec10b67",
        "2020-02-01",
        "2020-02-29",
    ),
    "electronics": p.SOURCES["electronics"],
}


def cap(base, pct):
    return base * (100 - pct) // 100


def profiles(panel, store):
    owners, prices, *_ = panel
    selected = {name: defaultdict(list) for name in GROUPS}
    metrics = {
        name: Counter(eligible=0, missing=0, conflict=0, watches=0, users=0, joins=0)
        for name in GROUPS
    }
    for user, items in owners.items():
        enrolled = []
        for item, flags in items.items():
            views = flags & p.DAYS
            if (
                views.bit_count() < 2
                or flags & p.PURCHASE
                or not prices[views.bit_length() - 1][item]
            ):
                continue
            enrolled.append((item, views.bit_length() == 14))
        if not enrolled:
            continue
        draw, _ = p.assignment(store, user)
        for name in GROUPS:
            signal, percent = name.split("-")
            if draw >= int(percent):
                continue
            count = 0
            row = metrics[name]
            for item, last in enrolled:
                if signal == "last" and not last:
                    continue
                row["eligible"] += 1
                value = prices[13].get(item)
                if value:
                    selected[name][item].append(user)
                    count += 1
                else:
                    row["missing" if value is None else "conflict"] += 1
            row["users"] += bool(count)
            row["watches"] += count
            row["joins"] += p.batches(count)
    return selected, metrics


def histories(initial, slots):
    """Walk each time bucket once. Only products known at enrollment can be watched."""
    by_item = defaultdict(list)
    prior = initial.copy()
    raw = Counter(known=sum(bool(v) for v in initial.values()), observed=0, conflict=0)
    for t, bucket in enumerate(slots):
        for item, value in bucket.items():
            if not initial.get(item):
                continue
            if not value:
                raw["conflict"] += 1
                continue
            raw["observed"] += 1
            if prior[item] != value:
                by_item[item].append((t, value))
                prior[item] = value
    return by_item, raw


def select(series, base):
    """Lower records and crossed tiers are public filters for a common enrollment date."""
    low = base
    records = []
    tiers = []
    for t, price in series:
        if price < low:
            records.append((t, price))
            if any(price <= cap(base, pct) < low for pct in CUTS):
                tiers.append((t, price))
            low = price
    paths = {"changes": series, "low": records, "tiers": tiers}
    for pct in CUTS:
        goal = cap(base, pct)
        p.require(
            len(
                {next((t for t, v in seq if v <= goal), None) for seq in paths.values()}
            )
            == 1
        )
    return paths


def quotes(item, base, series, slots, pct):
    """First crossing and work when a change carries no amount or only a lower bound."""
    goal = cap(base, pct)
    extra = (base + 19) // 20
    first = None
    paid = False
    bound = 0
    for i, (t, value) in enumerate(series, 1):
        if value > goal:
            continue
        if first is None:
            first = (i, t)
        bound += 1
        if value + extra <= goal:
            paid = True
            break
    n, t = first or (len(series), None)
    hit = first is not None
    near = hit and t > 0 and slots[t - 1].get(item, 0) > goal
    return {
        "hit": int(hit),
        "adjacent": int(near),
        "first_slot": int(t == 0),
        "blind": n,
        "blind_one": min(1, n),
        "blind_three": min(3, n),
        "hit_one": int(hit and n <= 1),
        "hit_three": int(hit and n <= 3),
        "fee_hit": int(paid),
        "bound_checks": bound,
    }


def tallies(panel, slots, store):
    groups, enrollment = profiles(panel, store)
    initial = panel[1][13]
    changed, raw = histories(initial, slots)
    feeds = {item: select(series, initial[item]) for item, series in changed.items()}
    for kind in FEEDS:
        batches = Counter(t for parts in feeds.values() for t, _ in parts[kind])
        raw[kind + "_rows"] = sum(batches.values())
        raw[kind + "_post"] = sum(p.batches(n) for n in batches.values())
    seen = {item for bucket in slots for item, v in bucket.items() if v}
    for name, group in groups.items():
        row = enrollment[name]
        row["products"] = len(group)
        row["subscribe"] = p.batches(len(group))
        row["with_change"] = 0
        row["never_seen_again"] = 0
        row["changed_products"] = 0
        public = {k: Counter() for k in FEEDS}
        direct = {k: Counter() for k in FEEDS}
        for item, users in group.items():
            n = len(users)
            if item not in seen:
                row["never_seen_again"] += n
            if item in feeds:
                row["changed_products"] += 1
                row["with_change"] += n
                for k, parts in feeds[item].items():
                    for t, _ in parts:
                        public[k][t] += 1
                        for user in users:
                            direct[k][t, user] += 1
            for pct in CUTS:
                work = quotes(item, initial[item], changed.get(item, ()), slots, pct)
                for label, count in work.items():
                    row[f"d{pct}_{label}"] += count * n
        for kind in FEEDS:
            row[kind + "_rows"] = sum(public[kind].values())
            row[kind + "_post"] = sum(p.batches(n) for n in public[kind].values())
            row[kind + "_individual"] = sum(direct[kind].values())
            row[kind + "_direct"] = sum(p.batches(n) for n in direct[kind].values())
    return raw, enrollment


def starts(store):
    _, _, start, end = SOURCES[store]
    return [date.fromisoformat(start)] if store == "feb" else p.data_windows(start, end)


def run(root, store):
    name, digest, *_ = SOURCES[store]
    archive = root / Path(name).name
    with archive.open("rb") as f:
        p.require(hashlib.file_digest(f, "sha256").hexdigest() == digest)
    windows = starts(store)
    lookup = {
        (day + timedelta(days=x)).isoformat(): (i, x)
        for i, day in enumerate(windows)
        for x in range(28)
    }
    panels = [p.new_panel() for _ in windows]
    slots = [[{} for _ in range(SLOTS)] for _ in windows]
    total = 0
    with gzip.open(archive, "rt", newline="", encoding="utf8") as stream:
        reader = csv.reader(stream)
        p.require(next(reader) == p.HEADER.split(","))
        for stamp, event, sku, _, _, _, price, owner, _ in reader:
            total += 1
            key = lookup.get(stamp[:10])
            if key is None:
                continue
            index, d = key
            if d < 14:
                p.collect(panels[index], d, event, int(sku), int(owner), price)
            elif event == "view":
                t = (d - 14) * 96 + int(stamp[11:13]) * 4 + int(stamp[14:16]) // 15
                merge(slots[index][t], int(sku), p.cents(price))
    groups = {k: Counter() for k in GROUPS}
    base = Counter()
    for panel, buckets in zip(panels, slots, strict=True):
        raw, stats = tallies(
            panel, buckets, "electronics" if store == "electronics" else "cosmetics"
        )
        base.update(raw)
        for k, row in stats.items():
            groups[k].update(row)
    report = {
        "sha256": digest,
        "rows": total,
        "windows": [d.isoformat() for d in windows],
        "public": base,
        "groups": groups,
    }
    return report | {"costs": summary(report)}


def replay(root, workers=1):
    names = list(SOURCES)
    if workers == 1:
        return {name: run(root, name) for name in names}
    with ProcessPoolExecutor(
        max_workers=min(workers, 3), mp_context=get_context("fork")
    ) as pool:
        return dict(zip(names, pool.map(run, [root] * len(names), names), strict=True))


def measure_routes(report, pct, name="return-10", feed="changes"):
    """Charge one unit per batched delivery, registration or HTTP request as applicable."""
    p.require(pct in CUTS and feed in FEEDS)
    row = report["groups"][name]
    public = report["public"]
    n = row["watches"]
    selected = row[f"d{pct}_hit"]
    direct = row[feed + "_direct"]
    shared = row[feed + "_post"]
    full = public[feed + "_post"]
    setup = row["joins"]
    subscription = row["subscribe"]
    upstream = 3 * (row["products"] + row["changes_rows"])
    charges = {
        "solo": row[feed + "_individual"],
        "solo_join": row[feed + "_individual"] + n,
        "direct": direct,
        "direct_join": direct + setup,
        "relay": direct + shared,
        "relay_join": direct + shared + setup + subscription,
        "catalog": direct + full,
        "hosted": shared,
        "hosted_join": shared + setup + subscription,
        "seller_checked": direct + shared + setup + subscription + upstream,
    }
    output = {}
    for kind, delivery in charges.items():
        later = delivery + 3 * selected
        baseline = later + 3 * n
        comparison = {"enroll": baseline, "defer": later}
        if feed == "changes":
            comparison.update(
                no_amount=delivery + 3 * row[f"d{pct}_blind"],
                no_amount_enroll=delivery + 3 * (n + row[f"d{pct}_blind"]),
                fee_item_only=delivery + 3 * row[f"d{pct}_bound_checks"],
                fee_total=delivery + 3 * row[f"d{pct}_fee_hit"],
            )
        output[kind] = comparison
    return output


def summary(report):
    return {
        k: {str(cut): measure_routes(report, cut, feed=k) for cut in CUTS}
        for k in FEEDS
    }


def totals(data, stores, pct, route, feed="changes", name="return-10"):
    counts = Counter()
    for store in stores:
        counts.update(measure_routes(data[store], pct, name, feed)[route])
    return counts


def tenfold_room(watches, first):
    """Maximum common noncart units for at least tenfold, negative if infeasible."""
    return watches // 3 - 3 * first


def validate(data):
    p.require(set(data) == set(SOURCES))
    prior = json.loads(p.REPORT.with_name("stream-interest.json").read_bytes())
    for store, report in data.items():
        p.require(report["sha256"] == SOURCES[store][1] and report["rows"] > 0)
        p.require(report["windows"] == [d.isoformat() for d in starts(store)])
        p.require(set(report["groups"]) == set(GROUPS))
        p.require(report["costs"] == summary(report))
        public = report["public"]
        p.require(public["changes_rows"] <= public["observed"])
        for name, row in report["groups"].items():
            p.require(all(type(v) is int and v >= 0 for v in row.values()))
            n = row["watches"]
            p.require(row["eligible"] == n + row["missing"] + row["conflict"])
            p.require(
                row["users"] <= row["joins"] <= n
                and row["products"] <= min(n, public["known"])
            )
            p.require(
                row["changed_products"] <= min(row["products"], row["with_change"])
            )
            p.require(row["with_change"] + row["never_seen_again"] <= n)
            p.require(row["changes_rows"] >= row["low_rows"] >= row["tiers_rows"])
            for kind in FEEDS:
                p.require(
                    row[kind + "_post"]
                    <= public[kind + "_post"]
                    <= public[kind + "_rows"]
                )
                p.require(
                    row[kind + "_post"]
                    <= row[kind + "_direct"]
                    <= row[kind + "_individual"]
                )
                p.require(
                    row[kind + "_post"]
                    <= row[kind + "_rows"]
                    <= row[kind + "_individual"]
                )
            maximum = n
            min_checks = 0
            for pct in CUTS:
                key = f"d{pct}_"
                hits = row[key + "hit"]
                p.require(
                    row[key + "adjacent"] + row[key + "first_slot"]
                    <= hits
                    <= min(row["with_change"], maximum)
                )
                p.require(row[key + "fee_hit"] <= min(row[key + "bound_checks"], hits))
                p.require(row[key + "bound_checks"] <= row["changes_individual"])
                p.require(row[key + "hit_one"] <= row[key + "hit_three"] <= hits)
                p.require(
                    row[key + "blind_one"]
                    == row["with_change"]
                    <= row[key + "blind_three"]
                    <= row[key + "blind"]
                    <= row["changes_individual"]
                )
                p.require(row[key + "blind"] >= min_checks)
                maximum = hits
                min_checks = row[key + "blind"]
            if store in ("nov", "oct", "electronics") and name != "last-10":
                key = {
                    "nov": "cosmetics_november",
                    "oct": "cosmetics",
                    "electronics": "electronics",
                }[store]
                original = prior[key]
                check = original["cases"][name]
                p.require(
                    report["rows"] == original["rows"]
                    and original["sha256"] == report["sha256"]
                )
                p.require(n == check["watches"] + check["already"])
                p.require(
                    public["changes_rows"] == check["known"]
                    and public["changes_post"] == check["known_pack"]
                )
    return sum(entry["rows"] for entry in data.values())


def digest(data):
    lines = []
    for store, report in data.items():
        row = report["groups"]["return-10"]
        for pct in CUTS:
            metrics = measure_routes(report, pct)
            lines.append(
                [
                    store,
                    pct,
                    row["watches"],
                    row[f"d{pct}_hit"],
                    metrics["direct"]["enroll"],
                    metrics["direct"]["defer"],
                    metrics["relay_join"]["defer"],
                ]
            )
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.save and not args.archives:
        parser.error("--save requires --archives")
    data = (
        replay(args.archives, args.workers)
        if args.archives
        else json.loads(OUT.read_bytes())
    )
    n = validate(data)
    if args.save:
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    elif args.archives:
        p.require(data == json.loads(OUT.read_bytes()))
    print("source rows", n)
    print("store cut watches first direct_enroll direct_defer relay_join_defer")
    for row in digest(data):
        print(*row)
    for pct in CUTS:
        for cohort, stores in (
            ("dec-jan-feb", ("dec", "jan", "feb")),
            ("all", tuple(SOURCES)),
        ):
            print(
                cohort,
                pct,
                {
                    mode: dict(totals(data, stores, pct, mode))
                    for mode in ("direct", "relay", "relay_join", "seller_checked")
                },
            )


if __name__ == "__main__":
    main()

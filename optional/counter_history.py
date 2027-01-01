"""Offline seller cart payback replay. Retains aggregate cells only."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from optional import unsignalled_history as source

OUT = source.REPORT.with_name("counter-history.json")
MONTHS = source.MONTHS
N = 68
METHODS = ("unit", "unit_memo", "shipping", "memo", "full")
SCENARIOS = {
    "one": (1, 4, None),
    "ten": (10, 4, None),
    "all": (100, 4, None),
    "aligned": (10, 4, 2),
    "often": (10, 1, None),
}
PLANS = (
    "catalog",
    "id100",
    "popular",
    "recent",
    "trained",
    "volume",
    "twice",
    "oracle",
    "pull",
    "lazy",
)


def require(ok):
    if not ok:
        raise ValueError("Invalid counter replay")


def load(root, month):
    path = root / (month + ".csv.gz")
    with path.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest()
            == source.lead.board.MONTHS[month]
        )
    people = defaultdict(dict)
    daily = [{} for _ in range(10)]
    slots = [{} for _ in range(N)]
    views = Counter()
    initial = Counter()
    with gzip.open(path, "rt", newline="") as f:
        rows = csv.reader(f)
        require(next(rows) == source.lead.pool.HEADER.split(","))
        for stamp, event, sku, _, _, _, value, owner, _ in rows:
            day = int(stamp[8:10])
            if day > 27 or event != "view" and not (day <= 10 and event == "purchase"):
                continue
            item = int(sku)
            if day <= 10:
                bucket = people[int(owner)]
                bucket[item] = bucket.get(item, 0) | (
                    1024 if event == "purchase" else 1 << (day - 1)
                )
            if event == "view":
                views[item] += 1
                price = source.lead.pool.cents(value)
                if day <= 10:
                    source.merge(daily[day - 1], item, price)
                    initial[item] += 1
                else:
                    t = (day - 11) * 4 + int(stamp[11:13]) // 6
                    source.merge(slots[t], item, price)
    enrollments = []
    for owner, items in people.items():
        draw = source.lead.pool.assignment("counter-participation", owner)[0]
        phase = source.lead.pool.assignment("unsignalled", owner)[1] % 4
        for item, bits in items.items():
            if bits >= 1024 or bits.bit_count() < 2:
                continue
            base = daily[bits.bit_length() - 1][item]
            cap = source.amount(base, 0) * 95 // 100
            if base and not 0 < source.amount(daily[9].get(item, 0), 0) <= cap:
                enrollments.append((draw, phase, item, cap))
    return views, initial, enrollments, slots


def observe(cell, slots, item, cap, times):
    cell["pairs"] += 1
    seen = set()
    for t in times:
        cell["reads"] += 1
        cell["read_mask"] |= 1 << t
        p = slots[t].get(item, 0)
        if not p:
            cell["missing"] += 1
            continue
        if p > cap:
            continue
        bucket = t // 28
        fixed = source.amount(p, 0)
        total = fixed + (0 if bucket == 1 else 100)
        if total <= cap:
            cell["hits"] += 1
            cell["hit_mask"] |= 1 << t
            break
        fresh = (bucket, p) not in seen
        seen.add((bucket, p))
        cell["unit"] += 1
        cell["unit_mask"] |= 1 << t
        if fresh:
            cell["unit_memo"] += 1
            cell["unit_memo_mask"] |= 1 << t
        if fixed <= cap:
            cell["shipping"] += 1
            cell["shipping_mask"] |= 1 << t
            if fresh:
                cell["memo"] += 1
                cell["memo_mask"] |= 1 << t


def collect(root, month):
    views, initial, users, slots = load(root, month)
    histories = {}
    for name, (percent, stride, force) in SCENARIOS.items():
        cells = defaultdict(Counter)
        for draw, phase, item, cap in users:
            if draw < percent:
                start = phase % stride if force is None else force
                observe(cells[item], slots, item, cap, range(start, N, stride))
        histories[name] = dict(cells)
    print(month, len(users), flush=True)
    return views, initial, histories


def top(views, catalog):
    return sorted(catalog & views.keys(), key=lambda i: (-views[i], i))[:100]


def compare(previous, earlier, initial, cells, periods):
    catalog = set(initial)
    require(set(cells) <= catalog)
    choices = {
        "catalog": catalog,
        "popular": top(previous, catalog),
        "id100": sorted(catalog)[:100],
        "recent": top(initial, catalog),
    }
    counts = {
        k: sum(c[k] for c in cells.values())
        for k in ("pairs", "reads", "missing", "hits")
    }
    counts.update(products=len(cells), catalog=len(catalog), periods=periods)
    results = {}
    for method in METHODS:
        plans = {}
        rejected = sum(c[method] for c in cells.values())
        choices["trained"] = [
            k for k, c in earlier.items() if k in catalog and c[method] > periods
        ]
        choices["volume"] = [
            k
            for k, c in earlier.items()
            if k in catalog and c[method] + c["hits"] > periods
        ]
        choices["twice"] = [
            k
            for k, c in earlier.items()
            if k in catalog and c[method] + c["hits"] > 2 * periods
        ]
        choices["oracle"] = [k for k, c in cells.items() if c[method] > periods]
        for key, items in choices.items():
            match = [cells[k] for k in items if k in cells]
            saved = sum(c[method] for c in match)
            made = len(items) * periods
            exposed = sum(c["reads"] for c in match)
            plans[key] = {
                "items": len(items),
                "produced": made,
                "avoided": saved,
                "exposed": exposed,
                "winners": sum(c[method] > periods for c in match),
                "empty": len(items) - len(match),
                "net_requests": 3 * (saved - made),
                "separate_net": 3 * (saved - made) - exposed,
            }
        for key in ("pull", "lazy"):
            candidate = key == "pull"
            masks = [
                c["hit_mask"] | c[method + "_mask"] if candidate else c["read_mask"]
                for c in cells.values()
            ]
            made = sum(mask.bit_count() for mask in masks)
            extra = counts["hits"] + rejected if candidate else counts["reads"]
            plans[key] = {
                "produced": made,
                "avoided": rejected,
                "exposed": extra,
                "net_requests": 3 * (rejected - made),
                "separate_net": 3 * (rejected - made) - extra,
            }
        results[method] = {
            "rejections": rejected,
            "direct_requests": counts["reads"]
            + 3 * (counts["pairs"] + counts["hits"] + rejected),
            "plans": plans,
        }
    return {"counts": counts, "methods": results}


def replay(root, workers=1):
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        from multiprocessing import get_context

        with ProcessPoolExecutor(
            max_workers=workers, mp_context=get_context("fork")
        ) as pool:
            months = list(pool.map(collect, [root] * len(MONTHS), MONTHS))
    else:
        months = [collect(root, m) for m in MONTHS]
    data = {}
    for i, m in enumerate(MONTHS[1:], 1):
        previous, _, earlier = months[i - 1]
        _, initial, current = months[i]
        data[m] = {
            name: compare(
                previous,
                earlier[name],
                initial,
                current[name],
                17 if force is not None else N,
            )
            for name, (_, _, force) in SCENARIOS.items()
        }
    return data


def aggregate(data, scenario):
    counts = Counter()
    result = {
        key: {"totals": Counter(), "plans": defaultdict(Counter)} for key in METHODS
    }
    for trials in data.values():
        sample = trials[scenario]
        counts.update(sample["counts"])
        for method, row in sample["methods"].items():
            cell = result[method]
            cell["totals"].update({k: v for k, v in row.items() if k != "plans"})
            for plan, cost in row["plans"].items():
                cell["plans"][plan].update(cost)
    return counts, result


def validate(data):
    require(set(data) == set(MONTHS[1:]))
    old = json.loads(source.REPORT.read_bytes())
    for month, trials in data.items():
        require(set(trials) == set(SCENARIOS))
        for name, sample in trials.items():
            h = sample["counts"]
            require(h["periods"] == (17 if name == "aligned" else N))
            require(
                0 <= h["hits"] <= h["pairs"] <= h["reads"] <= h["pairs"] * h["periods"]
            )
            require(
                h["missing"] + h["hits"] <= h["reads"] and h["products"] <= h["catalog"]
            )
            require(set(sample["methods"]) == set(METHODS))
            methods = sample["methods"]
            for row in methods.values():
                rejected = row["rejections"]
                require(0 <= rejected <= h["reads"] - h["missing"] - h["hits"])
                require(
                    row["direct_requests"]
                    == h["reads"] + 3 * (h["pairs"] + h["hits"] + rejected)
                )
                require(set(row["plans"]) == set(PLANS))
                plans = row["plans"]
                for key, p in plans.items():
                    require(all(type(v) is int for v in p.values()))
                    require(
                        0 <= p["avoided"] <= min(rejected, p["exposed"]) <= h["reads"]
                    )
                    require(p["net_requests"] == 3 * (p["avoided"] - p["produced"]))
                    require(p["separate_net"] == p["net_requests"] - p["exposed"])
                    if key in ("pull", "lazy"):
                        require(
                            p["avoided"] == rejected
                            and 0 <= p["produced"] <= p["exposed"]
                        )
                    else:
                        require(p["produced"] == h["periods"] * p["items"])
                        require(
                            0
                            <= p["winners"]
                            <= p["items"] - p["empty"]
                            <= h["products"]
                        )
                        require(0 <= p["items"] <= h["catalog"] and p["empty"] >= 0)
                        require(p["net_requests"] <= plans["oracle"]["net_requests"])
                require(plans["catalog"]["items"] == h["catalog"])
                require(plans["catalog"]["avoided"] == rejected)
                require(plans["catalog"]["exposed"] == h["reads"])
                require(plans["catalog"]["empty"] == h["catalog"] - h["products"])
                require(plans["catalog"]["winners"] == plans["oracle"]["items"])
                require(plans["twice"]["items"] <= plans["volume"]["items"])
                require(plans["trained"]["items"] <= plans["volume"]["items"])
                require(plans["pull"]["produced"] <= plans["lazy"]["produced"])
                require(plans["pull"]["exposed"] == rejected + h["hits"])
            for a, b in (
                ("full", "memo"),
                ("memo", "shipping"),
                ("shipping", "unit"),
                ("memo", "unit_memo"),
                ("unit_memo", "unit"),
            ):
                require(methods[a]["rejections"] <= methods[b]["rejections"])
            require(methods["full"]["rejections"] == 0)
        require(
            trials["all"]["counts"]["pairs"] == old[month]["main"]["counts"]["pairs"]
        )
        require(
            trials["ten"]["counts"]["pairs"]
            == trials["often"]["counts"]["pairs"]
            == trials["aligned"]["counts"]["pairs"]
        )
        require(
            trials["one"]["counts"]["pairs"]
            <= trials["ten"]["counts"]["pairs"]
            <= trials["all"]["counts"]["pairs"]
        )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cosmetics", type=Path)
    cli.add_argument("--workers", type=int, choices=(1, 2, 3, 4, 5), default=1)
    args = cli.parse_args()
    data = json.loads(OUT.read_bytes())
    validate(data)
    if args.cosmetics:
        require(replay(args.cosmetics, args.workers) == data)
    print("net requests saved versus direct", *PLANS)
    for name in SCENARIOS:
        _, methods = aggregate(data, name)
        for label, row in methods.items():
            print(name, label, *(row["plans"][p]["net_requests"] for p in PLANS))


if __name__ == "__main__":
    main()

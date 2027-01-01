"""Aggregate historical activity by shopper, public digest and first markdown day."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

from . import pool_interest as p
from .turns_interest import MONTHS

OUT = p.REPORT.with_name("digest-demand.json")
CHECKSUMS = {"2019-Oct": p.SOURCES["cosmetics"][1], **MONTHS}
CAPS = (16, 48, 192, 384, 768)
GROUPS = ("repeat", "cart", "any")
FIELDS = ("catalog", "popular", "local", "page_msgs", "page_rows", "page_count")
T = 14


def quantile(hist, percentile):
    count = sum(hist.values())
    if not count:
        return 0
    total = 0
    for size in sorted(hist):
        total += hist[size]
        if 100 * total >= count * percentile:
            return size
    raise ValueError("Bad quantile")


def spread(hist):
    return {
        "count": sum(hist.values()),
        "items": sum(x * y for x, y in hist.items()),
        "max": max(hist, default=0),
        **{f"p{n}": quantile(hist, n) for n in (50, 90, 95, 99)},
        **{f"ge{n}": sum(v for x, v in hist.items() if x >= n) for n in (2, *CAPS)},
    }


def public(prices, popularity, caps):
    # The last day viewed before the cutoff fixes the reference, including ambiguity.
    prior = {}
    for catalog in prices[:T]:
        prior.update(catalog)
    start = {k: v for k, v in prior.items() if v}
    index = {item: n for n, item in enumerate(sorted(start))}
    days = [[] for _ in range(T)]
    status = Counter(absent=0, invalid=0, usable=0)
    for item, reference in start.items():
        state = "absent"
        first = p.observed(prices[T:], item, reference)
        if first:
            days[first - 1].append(item)
        for catalog in prices[T:]:
            if catalog.get(item):
                state = "usable"
                break
            if item in catalog:
                state = "invalid"
        status[state] += 1

    rank = {}
    page_info = {c: {} for c in caps}
    for day, offers in enumerate(days, 1):
        popular = sorted(offers, key=lambda k: (-popularity[k], k))
        position = {item: i + 1 for i, item in enumerate(popular)}
        for i, item in enumerate(sorted(offers), 1):
            rank[item] = (day, i, position[item])
        for cap in caps:
            # Fixed ranges from day 15, shared by every recipient of that range.
            for page, count in Counter(index[item] // cap for item in offers).items():
                times, rows = page_info[cap].get(page, (0, 0))
                page_info[cap][page] = (times + 1, rows + count)
    stats = {
        "seen": len(prior),
        "unusable_reference": len(prior) - len(start),
        "start": len(start),
        "later": dict(status),
        "new_by_day": [len(x) for x in days],
        "first_hits": len(rank),
        "store_pages": {
            str(c): sum(x[0] for x in details.values())
            for c, details in page_info.items()
        },
    }
    return stats, index, rank, page_info


class Group:
    """Never serialize owners, products, pages, or individual histories."""

    def __init__(self, caps):
        self.sizes = Counter()
        self.daily = Counter()
        self.hits = Counter()
        self.matrix = {c: dict.fromkeys(FIELDS, 0) for c in caps}
        self.matched = Counter(excluded=0, personal=0, same=0, other=0, miss=0, extra=0)
        self.candidates = 0

    def compare(self, last, day):
        if last is None:
            self.matched["excluded"] += 1
        elif last:
            self.matched["personal"] += 1
            self.matched["same" if last == day else "other" if day else "miss"] += 1
        elif day:
            self.matched["extra"] += 1

    def add(self, ids, index, rank, pages):
        if not ids:
            return
        self.sizes[len(ids)] += 1
        offers = [rank[k] for k in ids if k in rank]
        counts = Counter(day for day, _, _ in offers)
        self.daily.update(counts.values())
        if offers:
            self.hits[len(offers)] += 1
        positions = [index[k] for k in ids]
        for cap, row in self.matrix.items():
            row["catalog"] += sum(i <= cap for _, i, _ in offers)
            row["popular"] += sum(i <= cap for _, _, i in offers)
            row["local"] += sum(min(n, cap) for n in counts.values())
            groups = {pos // cap for pos in positions}
            row["page_count"] += len(groups)
            for page in groups:
                messages, lines = pages[cap].get(page, (0, 0))
                row["page_msgs"] += messages
                row["page_rows"] += lines

    def report(self, public):
        people = sum(self.sizes.values())
        return {
            "users": spread(self.sizes),
            "users_with_drop": spread(self.hits),
            "active_user_days": spread(self.daily),
            "all_msgs": people * sum(bool(x) for x in public["new_by_day"]),
            "all_rows": people * public["first_hits"],
            "missing_shop_reference": self.candidates
            - sum(x * y for x, y in self.sizes.items()),
            "per_view": dict(self.matched),
            "capacity": {str(c): r for c, r in self.matrix.items()},
        }


def simulate(panel, caps=CAPS):
    profiles, prices, popularity, _ = panel
    store, index, rank, pages = public(prices, popularity, caps)
    groups = {g: Group(caps) for g in GROUPS}
    per_view = {}
    probe = prices[T:]
    for items in profiles.values():
        sets = {g: [] for g in GROUPS}
        for sku, flags in items.items():
            views = flags & p.DAYS
            if not views or flags & p.PURCHASE:
                continue
            owned = ["any"]
            if views.bit_count() >= 2:
                owned.append("repeat")
            if flags & p.CART:
                owned.append("cart")
            if sku in index:
                prev = prices[views.bit_length() - 1][sku]
                if (sku, prev) not in per_view:
                    per_view[sku, prev] = p.observed(probe, sku, prev) if prev else None
                latest = per_view[sku, prev]
                day = rank[sku][0] if sku in rank else 0
            for g in owned:
                groups[g].candidates += 1
                if sku in index:
                    sets[g].append(sku)
                    groups[g].compare(latest, day)
        for key, ids in sets.items():
            groups[key].add(ids, index, rank, pages)
    return {"store": store, **{g: group.report(store) for g, group in groups.items()}}


def load_panel(path, month):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    p.require(digest == CHECKSUMS[month])
    ym = (
        month[:4]
        + "-"
        + {"Oct": "10", "Nov": "11", "Dec": "12", "Jan": "01", "Feb": "02"}[month[5:]]
    )
    n = 0
    panel = p.new_panel()
    counts = Counter()
    with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
        reader = csv.reader(stream)
        p.require(next(reader) == p.HEADER.split(","))
        for timestamp, event, sku, _, _, _, price, user, _ in reader:
            n += 1
            if timestamp[:7] != ym or not 2 <= int(timestamp[8:10]) <= 29:
                continue
            d = int(timestamp[8:10]) - 2
            counts[d] += 1
            p.collect(panel, d, event, int(sku), int(user), price)
    p.require(len(counts) == T * 2)
    info = {
        "sha256": digest,
        "rows": n,
        "included": sum(counts.values()),
        "url": p.BASE + "cosmetics/" + path.name,
    }
    return info, panel


def month_data(path, month):
    info, panel = load_panel(path, month)
    return {"source": info, **simulate(panel)}


def check(data):
    p.require(set(data) == set(CHECKSUMS))
    for month, x in data.items():
        source = x["source"]
        p.require(source["sha256"] == CHECKSUMS[month])
        p.require(0 < source["included"] <= source["rows"])
        p.require(source["url"] == p.BASE + f"cosmetics/{month}.csv.gz")
        shop = x["store"]
        p.require(shop["start"] + shop["unusable_reference"] == shop["seen"])
        p.require(sum(shop["later"].values()) == shop["start"])
        p.require(len(shop["new_by_day"]) == T)
        p.require(
            sum(shop["new_by_day"]) == shop["first_hits"] <= shop["later"]["usable"]
        )
        for signal in GROUPS:
            g = x[signal]
            for stat in ("users", "users_with_drop", "active_user_days"):
                s = g[stat]
                p.require(0 <= s["p50"] <= s["p90"] <= s["p95"] <= s["p99"] <= s["max"])
                p.require(s["count"] <= s["items"] <= s["max"] * s["count"])
                prev = s["count"]
                for limit in (2, *CAPS):
                    p.require(0 <= s[f"ge{limit}"] <= prev)
                    prev = s[f"ge{limit}"]
            owners = g["users"]["count"]
            days = g["active_user_days"]["count"]
            targets = g["active_user_days"]["items"]
            p.require(g["users_with_drop"]["count"] <= days <= g["all_msgs"])
            p.require(g["users_with_drop"]["count"] <= owners)
            p.require(
                targets
                == g["users_with_drop"]["items"]
                <= g["users"]["items"]
                <= x["any"]["users"]["items"]
            )
            p.require(
                g["all_msgs"] == owners * sum(bool(y) for y in shop["new_by_day"])
            )
            p.require(g["all_rows"] == owners * shop["first_hits"])
            dist = g["per_view"]
            p.require(dist["personal"] == dist["same"] + dist["other"] + dist["miss"])
            p.require(
                dist["same"] + dist["other"] + dist["extra"]
                <= targets
                <= dist["same"] + dist["other"] + dist["extra"] + dist["excluded"]
            )
            prev = dict.fromkeys(("catalog", "popular", "local"), 0)
            for c in CAPS:
                row = g["capacity"][str(c)]
                p.require(set(row) == set(FIELDS))
                p.require(owners <= row["page_count"] <= g["users"]["items"])
                p.require(days <= row["page_msgs"] <= row["page_rows"] <= g["all_rows"])
                p.require(targets <= row["page_rows"] <= c * row["page_msgs"])
                for k in prev:
                    p.require(prev[k] <= row[k] <= row["local"] <= targets)
                    prev[k] = row[k]
                if c >= g["active_user_days"]["max"]:
                    p.require(row["local"] == targets)
                if c >= max(shop["new_by_day"]):
                    p.require(row["catalog"] == row["popular"] == targets)


def render(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.save and not args.archives:
        parser.error("--save requires --archives")
    if args.archives:
        data = {}
        for month in CHECKSUMS:
            data[month] = month_data(args.archives / f"{month}.csv.gz", month)
            print(month, "done", flush=True)
    else:
        data = json.loads(OUT.read_bytes())
    check(data)
    if args.save:
        OUT.write_bytes(render(data))
    else:
        p.require(OUT.read_bytes() == render(data))
    print(
        "Verified anonymous digest counts",
        sum(d["source"]["rows"] for d in data.values()),
    )


if __name__ == "__main__":
    main()

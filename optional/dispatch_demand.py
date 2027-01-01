"""Count repeated decoding of the *same* daily offer. Only aggregates leave memory."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import timedelta
from fractions import Fraction
from pathlib import Path

from optional import pool_interest as base

OUT = base.REPORT.with_name("dispatch-demand.json")
SIZES = (100, 500, 2000)
ORDERS = ("id", "popular")
HOSTS = ("device", "split", "shared")
CUTS = (8, 10, 16, 100, 128, 512)


def check(value):
    if not value:
        raise ValueError("Inconsistent shared-offer demand")


def catalog(popularity, order):
    order_by = None if order == "id" else lambda k: (-popularity[k], k)
    return {key: i for i, key in enumerate(sorted(popularity, key=order_by))}


def quantile(hist, percentage):
    target = sum(hist.values()) * percentage
    total = 0
    for n, count in sorted(hist.items()):
        total += count
        if total * 100 >= target:
            return n
    return 0


class Counts:
    def __init__(self):
        self.totals = Counter(
            docs=0, watches=0, products=0, firsts=0, rows=0, rowsRepeated=0
        )
        self.hist = {"watches": Counter(), "products": Counter()}
        self.cuts = {
            key: {str(k): Counter(docs=0, watches=0, firsts=0) for k in CUTS}
            for key in self.hist
        }

    def add(self, rows, watches, products, firsts):
        t = self.totals
        t["docs"] += 1
        t["rows"] += rows
        t["rowsRepeated"] += rows * watches
        t["watches"] += watches
        t["products"] += products
        t["firsts"] += firsts
        for key, n in (("watches", watches), ("products", products)):
            self.hist[key][n] += 1
            for k in CUTS:
                if n >= k:
                    row = self.cuts[key][str(k)]
                    row["docs"] += 1
                    row["watches"] += watches
                    row["firsts"] += firsts

    def summary(self):
        result = dict(self.totals)
        for key, hist in self.hist.items():
            result[key + "PerDoc"] = {
                "single": hist[1],
                "p50": quantile(hist, 50),
                "p95": quantile(hist, 95),
                "max": max(hist, default=0),
                **self.cuts[key],
            }
        return result


def count_day(out, watches, index, size):
    """One department/zone can have many recipients for the same item.

    Owner and region numbers are ephemeral. The catalog partition never depends
    on the current price, number of recipients or identity of active products.
    """
    by_host = {h: {} for h in HOSTS}
    for owner, zone, item, first in watches:
        page = index[item] // size
        for host, scope in (("device", owner), ("split", zone), ("shared", 0)):
            key = (scope, page)
            group = by_host[host].get(key)
            if group is None:
                group = by_host[host][key] = [0, set(), 0]
            group[0] += 1
            group[1].add(item)
            group[2] += first
    for host, docs in by_host.items():
        for (_, page), (n, items, firsts) in docs.items():
            rows = min(size, len(index) - page * size)
            out[host].add(rows, n, len(items), firsts)


def read(root, store):
    relative, digest, start, end = base.SOURCES[store]
    archive = root / Path(relative).name
    with archive.open("rb") as f:
        check(hashlib.file_digest(f, "sha256").hexdigest() == digest)
    starts = base.data_windows(start, end)
    lookup = {
        (anchor + timedelta(days=d)).isoformat(): (i, d)
        for i, anchor in enumerate(starts)
        for d in range(28)
    }
    panels = [base.new_panel() for _ in starts]
    rows = included = 0
    with gzip.open(archive, "rt", newline="", encoding="utf8") as stream:
        reader = csv.reader(stream)
        check(next(reader) == base.HEADER.split(","))
        for stamp, event, item, _, _, _, price, owner, _ in reader:
            rows += 1
            key = lookup.get(stamp[:10])
            if key is None:
                continue
            included += 1
            i, d = key
            base.collect(panels[i], d, event, int(item), int(owner), price)
    return panels, {"sha256": digest, "rows": rows, "included_rows": included}


def workloads(users, daily):
    for rate in base.RATES:
        chosen = [
            (owner, zone, item, first)
            for owner, (draw, zone, items) in enumerate(users)
            if draw < rate
            for item, first, repeat, _ in items
            if repeat
        ]
        for day, prices in enumerate(daily, 1):
            live = [
                (owner, zone, item, first == day)
                for owner, zone, item, first in chosen
                if not first or day <= first
            ]
            yield (
                rate,
                live,
                Counter(
                    watches=len(live),
                    people=len({o for o, *_ in live}) if day == 1 else 0,
                    enrolled=len(live) if day == 1 else 0,
                    missing=sum(item not in prices for _, _, item, _ in live),
                    ambiguous=sum(prices.get(item) == 0 for _, _, item, _ in live),
                    hit=sum(first for _, _, _, first in live),
                ),
            )


def measure(root, store):
    panels, source = read(root, store)
    counts = defaultdict(lambda: {host: Counts() for host in HOSTS})
    traffic = {str(rate): Counter() for rate in base.RATES}
    for panel in panels:
        users, _ = base.cohort(store.partition("_")[0], panel)
        orders = {name: catalog(panel[2], name) for name in ORDERS}
        for rate, live, stats in workloads(users, panel[1][14:]):
            traffic[str(rate)].update(stats)
            for order, index in orders.items():
                for size in SIZES:
                    count_day(counts[f"{rate}-{order}-{size}"], live, index, size)
    summaries = {
        key: {h: counter.summary() for h, counter in by_host.items()}
        for key, by_host in counts.items()
    }
    return {**source, "traffic": traffic, "cases": summaries}


def validate_case(row, size, demand, unique):
    d, n, u = row["docs"], row["watches"], row["products"]
    check(n == demand["watches"] and u == unique)
    check(row["firsts"] == demand["hit"] and 0 < d <= u <= n)
    check(u <= row["rows"] <= size * d)
    check(n <= row["rowsRepeated"] <= size * n)
    check(n - d <= row["rowsRepeated"] - row["rows"] <= (n - d) * size)
    for key, total in (("products", u), ("watches", n)):
        hist = row[key + "PerDoc"]
        check(1 <= hist["p50"] <= hist["p95"] <= hist["max"] <= total)
        check(0 <= hist["single"] <= d and total >= 2 * d - hist["single"])
        if key == "products":
            check(hist["max"] <= size)
        last = row
        for k in CUTS:
            cut = hist[str(k)]
            check(all(0 <= cut[i] <= last[i] for i in ("docs", "firsts", "watches")))
            check(k * cut["docs"] <= cut["watches"] <= n - d + cut["docs"])
            check((cut["docs"] > 0) == (hist["max"] >= k))
            check(cut["firsts"] <= cut["watches"])
            check(row["firsts"] - cut["firsts"] <= n - cut["watches"])
            check(hist["single"] + cut["docs"] <= d)
            check(k * cut["docs"] + d - cut["docs"] <= total)
            if key == "watches":
                check(n - cut["watches"] <= (d - cut["docs"]) * (k - 1))
            else:
                check(all(cut[i] <= row["watchesPerDoc"][str(k)][i] for i in cut))
            last = cut


def validate(report):
    previous, pages = base.unpack()
    base.check(previous, pages)
    check(set(report) == set(base.SOURCES))
    for store, data in report.items():
        prior = previous[store]
        check(all(data[k] == prior[k] for k in ("sha256", "rows", "included_rows")))
        check(set(data["traffic"]) == {str(r) for r in base.RATES})
        cases = data["cases"]
        check(len(cases) == len(base.RATES) * len(ORDERS) * len(SIZES))
        for rate in base.RATES:
            demand = prior["cases"][f"return-{rate}-14"]
            check(
                data["traffic"][str(rate)]
                == {
                    k: demand[k]
                    for k in (
                        "watches",
                        "people",
                        "enrolled",
                        "hit",
                        "missing",
                        "ambiguous",
                    )
                }
            )
            unique = {
                "device": demand["watches"],
                "split": demand["segmented"],
                "shared": demand["product"],
            }
            for order in ORDERS:
                last = None
                for size in SIZES:
                    row = cases[f"{rate}-{order}-{size}"]
                    check(set(row) == set(HOSTS))
                    for host, values in row.items():
                        validate_case(values, size, demand, unique[host])
                        check(values["rowsRepeated"] == row["device"]["rowsRepeated"])
                        if last:
                            check(values["docs"] <= last[host]["docs"])
                            check(values["rows"] >= last[host]["rows"])
                        if rate == 10 and size == 100 and host != "device":
                            name = (
                                ("direct" if host == "shared" else "split")
                                + "_"
                                + order
                            )
                            check(values["docs"] == pages[store][name])
                            check(values["rows"] == pages[store][name + "_rows"])
                    for k in ("docs", "rows"):
                        check(row["shared"][k] <= row["split"][k] <= row["device"][k])
                    check(
                        row["device"]["watchesPerDoc"]
                        == row["device"]["productsPerDoc"]
                    )
                    last = row


def frontier(cases, rate, host):
    """Layouts minimizing parsed rows + k * documents for some nonnegative k.

    Return exact inclusive breakpoints. Different layouts can tie at an endpoint.
    This is a cost model, not a measurement of time per row.
    """
    layouts = {
        f"{order}-{size}": cases[f"{rate}-{order}-{size}"][host]
        for order in ORDERS
        for size in SIZES
    }
    for layout, row in layouts.items():
        lower = Fraction(0)
        upper = None
        for other in layouts.values():
            cost = other["rows"] - row["rows"]
            saving = row["docs"] - other["docs"]
            if saving == 0:
                if cost < 0:
                    break
                continue
            point = Fraction(cost, saving)
            if saving < 0:
                lower = max(point, lower)
            elif upper is None or point < upper:
                upper = point
        else:
            if upper is None or lower <= upper:
                yield layout, lower, upper


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument(
        "--frontier",
        type=int,
        choices=base.RATES,
        help="Show least-cost layouts by fixed document cost in equivalent rows",
    )
    args = parser.parse_args()
    if args.measure and not args.archives:
        parser.error("--measure requires --archives")
    if args.archives:
        data = {}
        for store in base.SOURCES:
            data[store] = measure(args.archives, store)
            print("Replayed", store, data[store]["traffic"]["10"], flush=True)
    else:
        data = json.loads(OUT.read_bytes())
    validate(data)
    if args.measure and not OUT.exists():
        with OUT.open("xb") as f:
            f.write(base.canonical(data))
    check(OUT.read_bytes() == base.canonical(data))
    print("Verified", sum(len(x["cases"]) * len(HOSTS) for x in data.values()), "cases")
    if args.frontier is not None:
        print("store / host / layout / minimum / maximum (fixed cost in rows)")
        for name, sample in sorted(data.items()):
            for host in HOSTS:
                for label, lo, hi in frontier(sample["cases"], args.frontier, host):
                    bounds = [
                        f"{float(x):.3f}" if x is not None else "+" for x in (lo, hi)
                    ]
                    print(name, host, label, *bounds)


if __name__ == "__main__":
    main()

"""Aggregate-only within-shop, within-account batching replay. Never contacts sellers."""

import argparse
import csv
import gzip
import hashlib
import json
import struct
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from multiprocessing import get_context
from pathlib import Path
from zoneinfo import ZoneInfo

from optional import evening_retail as retail
from optional import next_interest as src
from optional import pool_interest as pool

OUT = src.OUT.with_name("bouquet-interest.json")
WIDTHS = (1, 10, 50, 100)
PHASES = (1, 60, 900, 3600, 86400)
MODES = ("cart", "repeat", "cart_category", "repeat_category", "cart_recent")
DAY = 86400
HORIZON = 14
MONTHS = ("oct", "nov", "dec", "jan", "feb")


def check(ok):
    if not ok:
        raise ValueError("Inconsistent private list replay")


def batches(n, k):
    return (n + k - 1) // k


def histogram(hist):
    """Aggregate count and request cost from distinct list lengths."""
    people = sum(hist.values())
    items = sum(n * count for n, count in hist.items())

    def q(p):
        reach = 0
        for n, count in sorted(hist.items()):
            reach += count
            if reach * 100 >= p * people:
                return n
        return 0

    return {
        "lists": people,
        "items": items,
        "single": hist.get(1, 0),
        "p50": q(50),
        "p95": q(95),
        "p99": q(99),
        "maximum": max(hist, default=0),
        "ge10": sum(c for n, c in hist.items() if n >= 10),
        "ge50": sum(c for n, c in hist.items() if n >= 50),
        "ge100": sum(c for n, c in hist.items() if n >= 100),
        **{
            f"batch{k}": sum(batches(n, k) * c for n, c in hist.items()) for k in WIDTHS
        },
    }


@dataclass(slots=True)
class Interest:
    dates: int = 0
    views: int = 0
    last_view: int = -1
    adds: int = 0
    last_add: int = -1
    last_remove: int = -1
    bought: bool = False
    category: int = 0
    later_view: bool = False

    def log(self, t, action, category):
        if action == "view":
            self.dates |= 1 << (t // DAY)
            self.views += 1
            if t > self.last_view:
                self.last_view = t
                self.category = category
        elif action == "cart":
            self.adds += 1
            self.last_add = max(t, self.last_add)
        elif action == "remove_from_cart":
            self.last_remove = max(t, self.last_remove)
        elif action == "purchase":
            self.bought = True
        else:
            raise ValueError("Unknown observation")


class Panel:
    def __init__(self):
        self.owners = defaultdict(dict)
        self.prices = [{} for _ in range(28)]
        self.popularity = Counter()
        self.events = Counter()

    def record(self, t, action, item, price, user, category):
        d = t // DAY
        self.events[action] += 1
        if action == "view":
            prev = self.prices[d].get(item, price)
            self.prices[d][item] = price if prev == price else 0
        if d < 14:
            if action == "view":
                self.popularity[item] += 1
            items = self.owners[user]
            if item not in items:
                items[item] = Interest()
            items[item].log(t, action, category)
        elif action == "view":
            pair = self.owners.get(user, {}).get(item)
            if pair:
                pair.later_view = True


@dataclass(frozen=True, slots=True)
class Line:
    item: int
    category: int
    time: int
    copies: int
    hit: int
    unknown: int
    revisited: bool


def signals(panel, items, audit):
    active = {"cart": [], "repeat": []}
    for item, i in items.items():
        if not i.views:
            continue
        audit["seen"] += 1
        if i.bought:
            audit["bought"] += 1
            continue
        reference = panel.prices[i.last_view // DAY][item]
        if not reference:
            audit["no_price"] += 1
            continue
        audit["eligible"] += 1
        if i.adds:
            audit["ever_added"] += 1
            if i.last_remove >= i.last_add:
                audit["removed_or_tied"] += 1
        if i.dates.bit_count() < 2 and i.last_add <= i.last_remove:
            continue
        hit = unknown = 0
        for day, prices in enumerate(panel.prices[14:], 1):
            value = prices.get(item)
            if not value:
                unknown |= 1 << (day - 1)
            elif not hit and 100 * value <= 95 * reference:
                hit = day
        if i.last_add > i.last_remove:
            active["cart"].append(
                Line(item, i.category, i.last_add, i.adds, hit, unknown, i.later_view)
            )
        if i.dates.bit_count() >= 2:
            active["repeat"].append(
                Line(item, i.category, i.last_view, i.views, hit, unknown, i.later_view)
            )
    for key, lines in active.items():
        if not lines:
            continue
        lines.sort(key=lambda line: (-line.time, line.item))
        yield key, lines
        yield (
            key + "_category",
            [line for line in lines if line.category == lines[0].category],
        )
        if key == "cart" and lines[0].time >= 13 * DAY:
            yield "cart_recent", [line for line in lines if line.time >= 13 * DAY]


def phase_cost(lines, seconds):
    """Fixed daily buckets. Only time-of-day is reused, not prior actions or intent."""
    buckets = Counter(line.time % DAY // seconds for line in lines)
    return sum(batches(n, 100) for n in buckets.values())


def flexible(lines, delay=899):
    """Minimal bounded deferral count under a common deadline allowance, at most 100 per GET."""
    times = sorted(x.time % DAY for x in lines)
    requests = 0
    index = 0
    while index < len(times):
        requests += 1
        bound = min(DAY - 1, times[index] + delay)
        last = index + 100
        while index < min(last, len(times)) and times[index] <= bound:
            index += 1
    return requests


def independent(lines):
    """Each item stops at its own first lower observation. No shared private carts."""
    lengths = [line.hit or HORIZON for line in lines]
    separate = sum(lengths)
    if len(lines) <= 10:
        grouped = [max(lengths)] * 3
    else:
        counts = Counter(lengths)
        active = len(lines)
        grouped = [0] * 3
        for d in range(1, max(lengths) + 1):
            for i, width in enumerate(WIDTHS[1:]):
                grouped[i] += batches(active, width)
            active -= counts[d]
    return {
        "item_checks": separate,
        "item_hits": sum(bool(line.hit) for line in lines),
        "item_unknown": sum(
            (line.unknown & ((1 << days) - 1)).bit_count()
            for line, days in zip(lines, lengths, strict=True)
        ),
        **{f"item_batch{k}": v for k, v in zip(WIDTHS[1:], grouped, strict=True)},
    }


def measure(lines, ranks):
    """One alternative list stops after the first eligible day, hit or no personal confirmation."""
    n = len(lines)
    hit = min((line.hit for line in lines if line.hit), default=0)
    days = hit or HORIZON
    # First qualifying item in a fixed, ex ante most-recent-first scan.
    prefix = (
        next((i for i, line in enumerate(lines, 1) if line.hit == hit), n) if hit else n
    )
    mask = (1 << days) - 1
    out = {
        "actions": sum(x.copies for x in lines),
        "revisited": sum(x.revisited for x in lines),
        "checks": n * days,
        "days": days,
        "first": int(bool(hit)),
        "tied": int(bool(hit) and sum(x.hit == hit for x in lines) > 1),
        "unknown": sum((x.unknown & mask).bit_count() for x in lines),
        "selected_unknown": sum((x.unknown & mask).bit_count() for x in lines[:prefix])
        + sum((x.unknown & (mask >> 1)).bit_count() for x in lines[prefix:]),
        **independent(lines),
    }
    for k in WIDTHS:
        out[f"full{k}"] = days * batches(n, k)
        out[f"stop{k}"] = (days - 1) * batches(n, k) + batches(prefix, k)
    for seconds in PHASES:
        out[f"phase{seconds}"] = days * phase_cost(lines, seconds)
    out["flex900"] = days * flexible(lines)
    private = 4 * int(bool(hit))
    for k in WIDTHS[1:]:
        truncated = min((x.hit for x in lines[:k] if x.hit), default=0)
        out[f"lost{k}"] = int(bool(hit) and not truncated)
        out[f"later{k}"] = int(bool(hit) and truncated > hit)
        out[f"tenfold{k}"] = int(
            out["stop1"] + private >= 10 * (out[f"stop{k}"] + private)
        )
    # One actual Bouquet watch holds at most 100 items. Keep only lists
    # that already fit. Dropping an item silently would change the authorization.
    fits = int(n <= 100)
    unknown = 0
    for x in lines:
        unknown |= x.unknown
    on_hit = (1 << (days - 1)) if hit else 0
    out.update(
        fit_lists=fits,
        fit_days=fits * days,
        fit_serial=fits * out["stop1"],
        fit_first=fits * int(bool(hit)),
        fit_invalid_days=fits * (unknown & mask).bit_count(),
        fit_incomplete=fits * int(bool(unknown & on_hit)),
        fit_prefix_incomplete=fits
        * int(any(x.unknown & on_hit for x in lines[:prefix])),
        fit_tenfold=fits * out["tenfold100"],
    )
    for kind, index in ranks.items():
        pages = {index[x.item] // 100 for x in lines}
        out[f"{kind}_pages"] = days * len(pages)
        out[f"{kind}_rows"] = days * sum(
            min(100, len(index) - 100 * page) for page in pages
        )
    return out


def panels_summary(panels):
    hists = {m: Counter() for m in MODES}
    counts = {m: Counter() for m in MODES}
    audit = Counter()
    for p in panels:
        ranks = {
            "id": {sku: i for i, sku in enumerate(sorted(p.popularity))},
            "hot": {
                sku: i
                for i, sku in enumerate(
                    sorted(p.popularity, key=lambda x: (-p.popularity[x], x))
                )
            },
        }
        audit["sampled_events"] += sum(p.events.values())
        audit["removal_events"] += p.events["remove_from_cart"]
        audit["pre_users"] += len(p.owners)
        for items in p.owners.values():
            for key, lines in signals(p, items, audit):
                hists[key][len(lines)] += 1
                counts[key].update(measure(lines, ranks))
    return {
        "panels": len(panels),
        "audit": dict(audit),
        "groups": {
            key: {"sizes": dict(hists[key]), "work": dict(counts[key])} for key in MODES
        },
    }


def read_source(pair):
    root, key = pair
    file, digest, *_ = src.SOURCES[key]
    path = root / Path(file).name
    with path.open("rb") as f:
        check(hashlib.file_digest(f, "sha256").hexdigest() == digest)
    # Use the same 2nd-29th UTC dates in each cosmetics month, including February.
    if key in MONTHS:
        start = datetime.fromisoformat(src.SOURCES[key][2]).date() + timedelta(days=1)
        dates = [start]
    else:
        dates = src.starts(key)
    lookup = {
        (start + timedelta(days=d)).isoformat(): (i, d)
        for i, start in enumerate(dates)
        for d in range(28)
    }
    panels = [Panel() for _ in dates]
    rows = 0
    prev = ""
    with gzip.open(path, "rt", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        check(next(reader) == pool.HEADER.split(","))
        for stamp, action, sku, category, _, _, price, owner, _ in reader:
            rows += 1
            loc = lookup.get(stamp[:10])
            if loc is None:
                continue
            i, d = loc
            check(stamp[:10] >= prev)
            prev = stamp[:10]
            t = (
                d * DAY
                + int(stamp[11:13]) * 3600
                + int(stamp[14:16]) * 60
                + int(stamp[17:19])
            )
            panels[i].record(
                t,
                action,
                int(sku),
                pool.cents(price) if action == "view" else None,
                int(owner),
                int(category),
            )
    result = panels_summary(panels)
    print(key, rows, result["audit"], flush=True)
    return key, {"sha256": digest, "rows": rows, **result}


WEB = OUT.with_name("bouquet-interest-events.json")


def write_json(path, obj):
    path.write_text(json.dumps(obj, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def replay_web(root, workers):
    if workers == 1:
        return dict(read_source((root, key)) for key in (*MONTHS, "electronics"))
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("fork")
    ) as pool_exec:
        return dict(
            pool_exec.map(
                read_source, ((root, key) for key in (*MONTHS, "electronics"))
            )
        )


def grocery_lines():
    """Add store and product to the six verified columns of the same pinned RDS."""
    data = gzip.decompress(
        retail.verified(retail.coupons.FOLDER / "transactions.rds", "grocery")
    )

    def strings(pos, end):
        pair = struct.Struct(">ii")
        kind, n = pair.unpack_from(data, pos)
        check((kind, n) == (16, 1469307))
        pos += 8
        for _ in range(n):
            tag, size = pair.unpack_from(data, pos)
            check(tag & 255 == 9 and size > 0)
            pos += 8
            yield data[pos : pos + size]
            pos += size
        check(pos == end)

    for record, store, sku in zip(
        retail.grocery_rows(),
        strings(16989335, 33426102),
        strings(61342942, 82887037),
        strict=True,
    ):
        owner, basket, qty, sales, _, timestamp = record
        if qty > 0 and sales > 0:
            yield (owner, store), int(timestamp) // 60, basket, sku


def repeated(weeks, cut):
    """Per household and outlet, require distinct purchase dates in the four prior weeks."""
    days = Counter()
    for index in range(cut - 4, cut):
        for products in weeks.get(index, {}).values():
            days.update(products)
    return {item for item, n in days.items() if n >= 2}


def groceries(records):
    baskets = {}
    rows = 0
    for owner, minute, basket, sku in records:
        rows += 1
        first, when, products = baskets.setdefault(basket, (owner, minute, set()))
        check(first == owner and when == minute)
        products.add(sku)
    counts = Counter()
    books = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    firsts = {}
    zone = ZoneInfo("America/New_York")
    for basket, (owner, minute, products) in baskets.items():
        n = len(products)
        counts[n] += 1
        if owner[0] not in firsts or (minute, basket) < firsts[owner[0]][:2]:
            firsts[owner[0]] = minute, basket, n
        day = (datetime.fromtimestamp(minute * 60, zone).date() - retail.GROCERY).days
        check(0 <= day < 365)
        books[owner][day // 7][day].update(products)
    prior = Counter()
    matched = active = 0
    for weeks in books.values():
        for w in range(4, 52):
            if not any(i in weeks for i in range(w - 4, w)):
                continue
            active += 1
            items = repeated(weeks, w)
            if not items:
                continue
            prior[len(items)] += 1
            bought = set().union(*weeks.get(w, {}).values())
            matched += len(items & bought)
    return {
        "sha256": retail.DIGESTS["grocery"],
        "positive_lines": rows,
        "baskets": dict(counts),
        "first": dict(Counter(v[2] for v in firsts.values())),
        "prior": dict(prior),
        "active": active,
        "matched": matched,
    }


GROCERY = OUT.with_name("bouquet-interest-grocery.json")


def sizes(mapping):
    h = {int(n): count for n, count in mapping.items()}
    check(all(n > 0 and type(c) is int and c > 0 for n, c in h.items()))
    return h


def validate(rows):
    check(set(rows) == set(src.SOURCES))
    for month, r in rows.items():
        check(r["sha256"] == src.SOURCES[month][1])
        a = Counter(r["audit"])
        check(0 < a["sampled_events"] <= r["rows"])
        check(a["seen"] == a["bought"] + a["no_price"] + a["eligible"])
        groups = r["groups"]
        check(set(groups) == set(MODES))
        groupsizes = {}
        for mode, g in groups.items():
            h = histogram(sizes(g["sizes"]))
            groupsizes[mode] = h
            n = h["items"]
            u = h["lists"]
            w = g["work"]
            check(all(type(v) is int and v >= 0 for v in w.values()))
            check(u <= w["days"] <= HORIZON * u)
            check(w["revisited"] <= n <= w["actions"])
            check(
                w["fit_lists"]
                == sum(c for size, c in sizes(g["sizes"]).items() if size <= 100)
            )
            check(
                w["fit_prefix_incomplete"]
                <= w["fit_incomplete"]
                <= w["fit_first"]
                <= w["first"]
            )
            check(
                w["fit_incomplete"]
                <= w["fit_invalid_days"]
                <= w["fit_days"]
                <= w["fit_serial"]
                <= w["stop1"]
            )
            check(w["tied"] <= w["first"] <= u)
            check(w["first"] <= w["item_hits"] <= n)
            check(n <= w["checks"] == w["full1"] <= w["item_checks"] <= HORIZON * n)
            check(
                w["selected_unknown"]
                <= w["unknown"]
                <= w["item_unknown"]
                <= w["item_checks"] - w["item_hits"]
            )
            check(w["selected_unknown"] + w["first"] <= w["stop1"])
            check(w["phase86400"] == w["full100"] <= w["flex900"] <= w["phase900"])
            check(
                w["checks"]
                >= w["phase1"]
                >= w["phase60"]
                >= w["phase900"]
                >= w["phase3600"]
                >= w["phase86400"]
            )
            for kind in ("hot", "id"):
                check(
                    w["full100"]
                    <= w[kind + "_pages"]
                    <= w["checks"]
                    <= w[kind + "_rows"]
                    <= 100 * w[kind + "_pages"]
                )
            prior = (w["full1"], w["stop1"], w["item_checks"])
            for k in WIDTHS[1:]:
                full, stop, individual = (
                    w[f"full{k}"],
                    w[f"stop{k}"],
                    w[f"item_batch{k}"],
                )
                check(w["days"] <= stop <= full <= individual)
                check(full <= prior[0] and stop <= prior[1] and individual <= prior[2])
                check(full <= HORIZON * h[f"batch{k}"])
                check(w[f"tenfold{k}"] <= h["ge10"])
                check(w[f"lost{k}"] + w[f"later{k}"] <= w["first"])
                prior = (full, stop, individual)
        check(groupsizes["cart"]["items"] == a["ever_added"] - a["removed_or_tied"])
        for group in ("cart", "repeat"):
            check(
                groupsizes[group]["lists"] == groupsizes[group + "_category"]["lists"]
            )
            check(
                groupsizes[group]["items"] >= groupsizes[group + "_category"]["items"]
            )
    # The earlier pool replay kept per-product stop dates for repeated views.
    ref = json.loads(pool.REPORT.read_text())
    for original, key in (("cosmetics", "oct"), ("electronics", "electronics")):
        matched = ref[original]["cases"]["return-100-14"]
        g = rows[key]["groups"]["repeat"]
        h = histogram(sizes(g["sizes"]))
        w = g["work"]
        check((matched["people"], matched["enrolled"]) == (h["lists"], h["items"]))
        check(
            (
                matched["watches"],
                matched["hit"],
                matched["agent"],
                matched["missing"] + matched["ambiguous"],
            )
            == (w["item_checks"], w["item_hits"], w["item_batch100"], w["item_unknown"])
        )


def combined(rows, keys):
    result = {}
    for key in MODES:
        h = Counter()
        work = Counter()
        for month in keys:
            group = rows[month]["groups"][key]
            h.update(sizes(group["sizes"]))
            work.update(group["work"])
        costs = {}
        for k in WIDTHS:
            whole = work[f"full{k}"]
            stop = work[f"stop{k}"]
            independent = work["item_checks"] if k == 1 else work[f"item_batch{k}"]
            costs[str(k)] = {
                "alternative3": stop + 3 * work["first"],
                "alternative4": stop + 4 * work["first"],
                "every_product4": independent + 4 * work["item_hits"],
                "all_unknown_extra4": whole + 4 * (work["first"] + work["unknown"]),
                "ignored_items_if_one_get": sum(
                    max(0, n - k) * count for n, count in h.items()
                ),
            }
        result[key] = {"initial": histogram(h), "work": dict(work), "costs": costs}
    audit = Counter()
    for key in keys:
        audit.update(rows[key]["audit"])
    return {
        "rows": sum(rows[key]["rows"] for key in keys),
        "audit": dict(audit),
        "groups": result,
    }


def report(web, food):
    validate(web)
    check(food["sha256"] == retail.DIGESTS["grocery"])
    market = {k: histogram(sizes(food[k])) for k in ("first", "baskets", "prior")}
    check(market["baskets"]["lists"] == 155368 and market["first"]["lists"] == 2469)
    check(market["baskets"]["items"] <= food["positive_lines"])
    check(
        market["prior"]["lists"] <= food["active"]
        and food["matched"] <= market["prior"]["items"]
    )
    market.update(active=food["active"], matched=food["matched"])
    groups = {
        "cosmetics": MONTHS,
        "november": ["nov"],
        "other": [m for m in MONTHS if m != "nov"],
        "electronics": ["electronics"],
    }
    return {
        "grocery": market,
        **{name: combined(web, keys) for name, keys in groups.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.archives:
        web = replay_web(args.archives, args.workers)
        food = groceries(grocery_lines())
    else:
        web = json.loads(WEB.read_text())
        food = json.loads(GROCERY.read_text())
    summary = report(web, food)
    for path, data in ((WEB, web), (GROCERY, food), (OUT, summary)):
        if args.write and (args.archives or path == OUT):
            write_json(path, data)
        else:
            check(json.loads(path.read_text()) == json.loads(json.dumps(data)))
    print("Verified within-account retail totals.")


if __name__ == "__main__":
    main()

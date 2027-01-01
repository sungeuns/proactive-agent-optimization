"""How many anonymous store reads coincide? Aggregate only. Source files stay local."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/pool-interest.json"
PAGES = REPORT.with_name("pool-interest-pages.json")
PEAK = REPORT.with_name("pool-interest-peak.json")
BASE = "https://data.rees46.com/datasets/"
SOURCES = {
    "cosmetics": (
        "cosmetics/2019-Oct.csv.gz",
        "c6b2c2871f8b800157e173cfeedd146483305c7d8a4e6d3395fb88aeff767d16",
        "2019-10-01",
        "2019-10-31",
    ),
    "cosmetics_november": (
        "cosmetics/2019-Nov.csv.gz",
        "05dc46bf7da6e3bacba66f406a80ad538a7304a38159ec126c29ea78387a3137",
        "2019-11-01",
        "2019-11-30",
    ),
    "electronics": (
        "electronics-events/electronics-events.csv.gz",
        "cbcbedc28c39a6b2add493bbbd9f71c061ad9d84087b85e64c442e4d47f418e7",
        "2020-09-24",
        "2021-02-28",
    ),
}
HEADER = "event_time,event_type,product_id,category_id,category_code,brand,price,user_id,user_session"
SIGNALS = ("return", "any", "cart")
RATES = (1, 10, 100)
DURATIONS = (1, 7, 14)
CART = 1 << 14
PURCHASE = 1 << 15
DAYS = CART - 1


def require(condition):
    if not condition:
        raise ValueError("Inconsistent store cohort")


def cents(raw):
    value = Decimal(raw) * 100
    if value <= 0 or value != int(value):
        return 0
    return int(value)


def assignment(store, owner):
    # One participation draw per user, independent of the number of products.
    digest = hashlib.sha256(f"offerwatch-pool-v1|{store}|{owner}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 100, digest[8] % 8


def new_panel():
    return (
        defaultdict(dict),
        [{} for _ in range(28)],
        Counter(),
        [{} for _ in range(14)],
    )


def collect(panel, d, event, product, user, raw):
    profiles, prices, interest, observers = panel
    if event == "view":
        if d < 14:
            interest[product] += 1
        else:
            viewers = observers[d - 14]
            if viewers.setdefault(product, user) != user:
                viewers[product] = None
        value = cents(raw)
        old = prices[d].get(product, value)
        # Once incompatible, later observations cannot make this day unanimous.
        prices[d][product] = value if old == value else 0
    if d < 14 and event != "remove_from_cart":
        flag = 1 << d if event == "view" else CART if event == "cart" else PURCHASE
        items = profiles[user]
        items[product] = items.get(product, 0) | flag


def observed(day_prices, product, start_price):
    for day, catalog in enumerate(day_prices, 1):
        value = catalog.get(product)
        if value and value * 100 <= start_price * 95:
            return day
    return 0


def cohort(store, panel, detail=None):
    profiles, prices, _, observers = panel
    twice = [
        {k: price for k, price in catalog.items() if viewers[k] is None}
        for catalog, viewers in zip(prices[14:], observers, strict=True)
    ]
    hits = [Counter() for _ in range(14)]
    second = [0] * 14
    matched = delayed = 0
    users = []
    exclusions = Counter(views=0, bought=0, unclear=0, usable=0)
    for owner, items in profiles.items():
        interests = []
        for product, mask in items.items():
            views = mask & DAYS
            if not views:
                continue
            exclusions["views"] += 1
            if mask & PURCHASE:
                exclusions["bought"] += 1
                continue
            target = prices[views.bit_length() - 1][product]
            if not target:
                exclusions["unclear"] += 1
                continue
            exclusions["usable"] += 1
            first = observed(prices[14:], product, target)
            repeat = views.bit_count() > 1
            interests.append((product, first, repeat, bool(mask & CART)))
            if repeat and first and assignment(store, owner)[0] < 10:
                hits[first - 1][product] += 1
                day = observed(twice, product, target)
                if day:
                    require(first <= day)
                    second[day - 1] += 1
                    matched += day == first
                    delayed += day > first
        if interests:
            users.append((*assignment(store, owner), interests))
    if detail is not None:
        detail.update(
            first=[sum(day.values()) for day in hits],
            items=[len(day) for day in hits],
            largest=[max(day.values(), default=0) for day in hits],
            corroborated=second,
            same=matched,
            later=delayed,
        )
    return users, exclusions


def batches(size):
    return (size + 99) // 100


def ledger(users, prices, signal, percent):
    # A hit on day t cancels checks only from t+1. Private thresholds stay local.
    by_product = defaultdict(Counter)
    daily = [Counter() for _ in range(14)]
    enrolled = 0
    people = 0
    for draw, region, interests in users:
        if draw >= percent:
            continue
        ends = [0] * 15
        for product, first, repeat, cart in interests:
            if (signal == "return" and not repeat) or (signal == "cart" and not cart):
                continue
            stop = first or 14
            ends[stop] += 1
            by_product[product][stop, region] += 1
            if first:
                daily[first - 1]["hit"] += 1
        live = 0
        for day in range(14, 0, -1):
            live += ends[day]
            daily[day - 1]["agent"] += batches(live)
            daily[day - 1]["watches"] += live
        enrolled += live
        people += bool(live)
    for item, counts in by_product.items():
        by_stop = defaultdict(list)
        for (day, region), count in counts.items():
            by_stop[day].append((region, count))
        live = 0
        groups = set()
        for day in range(14, 0, -1):
            for region, count in by_stop.get(day, ()):
                live += count
                groups.add(region)
            if not live:
                continue
            row = daily[day - 1]
            price = prices[day - 1].get(item)
            row["product"] += 1
            row["segmented"] += len(groups)
            row["singleton"] += live == 1
            row["ten"] += live if live >= 10 else 0
            row["hundred"] += live if live >= 100 else 0
            row["missing"] += live if price is None else 0
            row["ambiguous"] += live if price == 0 else 0
    totals = Counter(enrolled=enrolled, people=people, hit=0)
    out = {}
    for day, row in enumerate(daily, 1):
        row["batch"] = batches(row["product"])
        totals.update(row)
        if day in DURATIONS:
            out[str(day)] = dict(totals)
    return out


def data_windows(start, end):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    count = (last - first).days - 1
    return [first + timedelta(days=i + 1) for i in range(0, count - 27, 28)]


def cases():
    for signal in SIGNALS:
        for rate in RATES:
            yield signal, rate, f"{signal}-{rate}"


def pages(users, interest):
    """Fixed public pages know only the training window, never the probe results."""
    selected = [
        (item, group, first or 14)
        for draw, group, items in users
        if draw < 10
        for item, first, repeat, _ in items
        if repeat
    ]
    index = {
        "id": sorted(interest),
        "popular": sorted(interest, key=lambda k: (-interest[k], k)),
    }
    page_for = {
        label: {item: pos // 100 for pos, item in enumerate(items)}
        for label, items in index.items()
    }
    counts = Counter(catalog=len(interest))
    for day in range(1, 15):
        pairs = {(item, group) for item, group, stop in selected if day <= stop}
        items = {item for item, _ in pairs}
        sizes = Counter(group for _, group in pairs)
        counts["direct"] += len(items)
        counts["split"] += len(pairs)
        counts["direct_batch"] += batches(len(items))
        counts["split_batch"] += sum(batches(size) for size in sizes.values())
        for label, lookup in page_for.items():
            split = {(lookup[item], group) for item, group in pairs}
            unified = {page for page, _ in split}
            for scope, occupied in (
                ("direct", unified),
                ("split", [page for page, _ in split]),
            ):
                key = f"{scope}_{label}"
                counts[key] += len(occupied)
                counts[key + "_rows"] += sum(
                    min(100, len(interest) - page * 100) for page in occupied
                )
    return counts


def run(root, store):
    relative, digest, start, end = SOURCES[store]
    path = root / Path(relative).name
    require(hashlib.sha256(path.read_bytes()).hexdigest() == digest)
    anchors = data_windows(start, end)
    lookup = {
        (day + timedelta(days=pos)).isoformat(): (window, pos)
        for window, day in enumerate(anchors)
        for pos in range(28)
    }
    panels = [new_panel() for _ in anchors]
    events = Counter()
    used = 0
    dates = set()
    with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream)
        require(next(reader) == HEADER.split(","))
        for timestamp, event, product, _, _, _, price, user, _ in reader:
            d = timestamp[:10]
            dates.add(d)
            events[event] += 1
            if d not in lookup:
                continue
            window, pos = lookup[d]
            used += 1
            collect(panels[window], pos, event, int(product), int(user), price)
    require(min(dates) == start and max(dates) == end)
    enroll = Counter()
    aggregated = defaultdict(Counter)
    page_counts = Counter()
    by_day = {}
    for anchor, panel in zip(anchors, panels, strict=True):
        detail = {}
        users, exclusions = cohort(store.partition("_")[0], panel, detail)
        by_day[anchor.isoformat()] = detail
        page_counts.update(pages(users, panel[2]))
        enroll.update(exclusions)
        for signal, rate, key in cases():
            result = ledger(users, panel[1][14:], signal, rate)
            for length, row in result.items():
                aggregated[f"{key}-{length}"].update(row)
    return (
        {
            "source": BASE + relative,
            "sha256": digest,
            "events": dict(events),
            "rows": sum(events.values()),
            "included_rows": used,
            "windows": [d.isoformat() for d in anchors],
            "dates": len(dates),
            "enrollment": dict(enroll),
            "cases": dict(aggregated),
        },
        page_counts,
        by_day,
    )


def check_peaks(report, peaks):
    require(set(report) == set(peaks))
    for name, sample in report.items():
        require(set(sample["windows"]) == set(peaks[name]))
        for n in DURATIONS:
            hit = sum(sum(w["first"][:n]) for w in peaks[name].values())
            require(hit == sample["cases"][f"return-10-{n}"]["hit"])
        for w in peaks[name].values():
            require(len(w["first"]) == 14)
            require(sum(w["first"]) >= sum(w["corroborated"]) == w["same"] + w["later"])
            for a, b, c in zip(w["first"], w["items"], w["largest"], strict=True):
                require(0 <= b <= a <= b * c and 0 <= c <= a)


def check(report, follow):
    require(set(report) == set(SOURCES))
    require(set(follow) == set(SOURCES))
    for store, sample in report.items():
        rel, digest, start, end = SOURCES[store]
        require(sample["sha256"] == digest and sample["source"] == BASE + rel)
        require(sample["windows"] == [d.isoformat() for d in data_windows(start, end)])
        require(
            sum(sample["events"].values())
            == sample["rows"]
            >= sample["included_rows"]
            > 0
        )
        require(
            set(sample["events"]) <= {"view", "cart", "purchase", "remove_from_cart"}
        )
        pop = sample["enrollment"]
        require(pop["views"] == pop["bought"] + pop["unclear"] + pop["usable"])
        matrix = sample["cases"]
        main = matrix["return-10-14"]
        pages = follow[store]
        require(pages["direct"] == main["product"])
        require(pages["direct_batch"] == main["batch"])
        require(pages["split"] == main["segmented"])
        require(pages["direct_batch"] <= pages["split_batch"])
        for order in ("id", "popular"):
            require(pages[f"direct_{order}"] <= pages[f"split_{order}"])
            for scope in ("direct", "split"):
                calls = pages[f"{scope}_{order}"]
                rows = pages[f"{scope}_{order}_rows"]
                require(pages[f"{scope}_batch"] <= calls <= pages[scope])
                require(pages[scope] <= rows <= 100 * calls)
        require(len(matrix) == len(SIGNALS) * len(RATES) * len(DURATIONS))
        require(matrix["any-100-1"]["enrolled"] == pop["usable"])
        for signal, rate, prefix in cases():
            prev = Counter()
            for n in DURATIONS:
                row = matrix[f"{prefix}-{n}"]
                w = row["watches"]
                require(
                    all(isinstance(v, int) and v >= prev[k] for k, v in row.items())
                )
                require(
                    0 < row["people"] <= row["enrolled"] <= w <= row["enrolled"] * n
                )
                require(row["enrolled"] == matrix[f"{prefix}-1"]["enrolled"])
                require(w - row["missing"] - row["ambiguous"] >= row["hit"])
                require(row["hit"] <= row["enrolled"])
                require(row["batch"] <= row["agent"] <= w)
                require(row["batch"] <= row["product"] <= row["segmented"] <= w)
                require(row["segmented"] <= row["product"] * 8)
                require(row["hundred"] <= row["ten"] <= w - row["singleton"])
                require(w <= matrix[f"any-{rate}-{n}"]["watches"])
                require(w <= matrix[f"{signal}-100-{n}"]["watches"])
                prev = row


def canonical(result):
    return (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()


def unpack():
    report = json.loads(REPORT.read_bytes())
    extra = json.loads(PAGES.read_bytes())
    return {**report, "cosmetics_november": extra["november"]}, extra["pages"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archives",
        type=Path,
        help="Directory containing all three original .gz files",
    )
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if args.measure and not args.archives:
        parser.error("measure requires the three archives")
    if args.archives:
        report, follow, peaks = {}, {}, {}
        for store in SOURCES:
            report[store], follow[store], peaks[store] = run(args.archives, store)
    else:
        report, follow = unpack()
        peaks = json.loads(PEAK.read_bytes())
    check_peaks(report, peaks)
    check(report, follow)
    for store, sample in report.items():
        print(store, sample["cases"]["return-10-14"], follow[store])
    extra = {"november": report.pop("cosmetics_november"), "pages": follow}
    for path, result in ((REPORT, report), (PAGES, extra), (PEAK, peaks)):
        if args.measure and not path.exists():
            with path.open("xb") as output:
                output.write(canonical(result))
        require(path.read_bytes() == canonical(result))

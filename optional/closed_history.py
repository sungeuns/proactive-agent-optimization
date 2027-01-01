"""Timestamp replay of store activity around price evidence. Emit aggregates only."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from . import digest_demand as digest
from . import pool_interest as pool

OUT = digest.OUT.with_name("closed-history.json")
HOUR = 3600
DAY = HOUR * 24
END = 14 * DAY
LIMITS = (1, 6, 24)
WAITS = (1, 5, 15, 30, 60)


@dataclass(frozen=True, order=True)
class Hit:
    at: int
    product: int
    category: str
    price: int
    unseen: bool


def collect(folder, month):
    path = folder / (month + ".csv.gz")
    with path.open("rb") as raw:
        digest_value = hashlib.file_digest(raw, "sha256").hexdigest()
    pool.require(digest_value == digest.CHECKSUMS[month])
    prices = [{} for _ in range(14)]
    masks = defaultdict(dict)
    latest = {}
    profiles = None
    events = defaultdict(list)
    history = defaultdict(list)
    included = 0
    with gzip.open(path, "rt", encoding="utf8", newline="") as src:
        rows = csv.reader(src)
        pool.require(next(rows) == pool.HEADER.split(","))
        for total, (stamp, event, item, category, _, _, raw, owner, _) in enumerate(
            rows, 1
        ):
            d = int(stamp[8:10]) - 16
            if not -14 <= d < 14:
                continue
            included += 1
            if d < 0:
                pool.require(profiles is None)
                if d == -1:
                    latest[owner] = max(stamp, latest.get(owner, ""))
                if event in ("view", "purchase"):
                    profile = masks[owner]
                    flag = pool.PURCHASE if event == "purchase" else 1 << (d + 14)
                    profile[item] = profile.get(item, 0) | flag
                    if event == "view":
                        price = pool.cents(raw)
                        table = prices[d + 14]
                        table[item] = price if table.get(item, price) == price else 0
                continue
            if profiles is None:
                profiles = enroll(masks, prices)
                masks.clear()
                prices.clear()
                wanted = {item for prof in profiles.values() for item in prof}
            watched = item in wanted and event == "view"
            if watched or owner in profiles:
                now = seconds(stamp)
                if watched:
                    history[item].append((now, owner, pool.cents(raw), category))
                if owner in profiles:
                    events[owner].append((now, item, category, event))
    for data in (events, history):
        for group in data.values():
            group.sort()
    source = {"rows": total, "included": included, "sha256": digest_value}
    prev = {u: seconds(latest[u]) for u in profiles if u in latest}
    return source, profiles, prev, events, history


def seconds(stamp):
    pool.require(stamp.endswith(" UTC"))
    return (
        (int(stamp[8:10]) - 16) * DAY
        + int(stamp[11:13]) * HOUR
        + int(stamp[14:16]) * 60
        + int(stamp[17:19])
    )


def enroll(masks, prices):
    profiles = {}
    for owner, table in masks.items():
        for item, bits in table.items():
            if not bits & pool.PURCHASE and bits.bit_count() >= 2:
                anchor = prices[bits.bit_length() - 1][item]
                if anchor:
                    profiles.setdefault(owner, {})[item] = anchor
    return profiles


def opportunity(owner, item, anchor, series):
    """Two distinct other viewers in an uninterrupted run of identical quotes."""
    last = None
    last_value = None
    unseen = True
    for at, batch in groupby(series, key=lambda x: x[0]):
        rows = list(batch)
        quotes = {(p, cat) for _, _, p, cat in rows}
        others = {u for _, u, _, _ in rows if u != owner}
        for _, u, p, _ in rows:
            if u == owner and p > 0 and p * 100 <= anchor * 95:
                unseen = False
        if len(quotes) != 1:
            last = None
            continue
        value = price, cat = quotes.pop()
        if not price or price * 100 > anchor * 95 or value != last_value:
            last = None
        if not price or price * 100 > anchor * 95 or not others:
            continue
        if len(others) > 1 or (last and last[1] not in others and at - last[0] <= HOUR):
            return Hit(at, int(item), cat, price, unseen)
        last = at, others.pop()
        last_value = value
    return None


def duration(owner, hit, series):
    """First observed conflict and independent matching timestamps up to it."""
    matched = []
    for t, u, price, cat in series:
        if t <= hit.at:
            continue
        if t >= hit.at + DAY:
            break
        if (price, cat) != (hit.price, hit.category):
            return t, matched
        if u != owner:
            matched.append(t)
    return hit.at + DAY, matched


def score(owner, hit, prev, events, series):
    at = hit.at
    before = max((t for t, *_ in events if t < at), default=prev)
    change, matched = duration(owner, hit, series)
    store = category = exact = END
    for t, product, cat, _ in events:
        if at <= t < at + DAY:
            store = min(store, t)
            if cat == hit.category and cat:
                category = min(category, t)
            if product == str(hit.product):
                exact = min(exact, t)
    quiet = before < at - 1800
    dormant = before < at - DAY
    follow = at + 2 * DAY <= END
    later = follow and any(at + DAY <= row[0] < at + DAY * 2 for row in events)
    row = Counter(
        {
            "people": 1,
            "unseen": int(hit.unseen),
            "quiet_30m": int(quiet),
            "quiet_24h": int(dormant),
            "observable_48h": int(follow),
            "active_day2": int(later),
        }
    )
    ready = quiet and hit.unseen
    row["ready"] = int(ready)
    for minutes in WAITS:
        cut = at + minutes * 60
        row[f"{minutes}m_shop"] = int(ready and store < min(cut, change))
        row[f"{minutes}m_changed"] = int(ready and change < cut and change <= store)
        row[f"{minutes}m_pending"] = int(ready and cut <= min(change, store))
    for hours in LIMITS:
        end = at + hours * HOUR
        stable = change >= end
        last_span = min(hours * HOUR // 6, HOUR)
        supported = stable and any(end - last_span <= t < end for t in matched)
        absent = store >= end
        counts = {
            "store": store < end,
            "category": category < end,
            "item": exact < end,
            "prior_or_store": not quiet or not absent,
            "store_before_change": store < min(change, end),
            "no_change": stable,
            "supported": supported,
            "supported_absent": supported and absent,
            "quiet_absent": quiet and absent,
            "dormant_absent": dormant and absent,
            "later_absent": later and absent,
            "unseen_absent": hit.unseen and absent,
            "strict": quiet and hit.unseen and supported,
            "strict_absent": quiet and hit.unseen and supported and absent,
        }
        row.update({f"{hours}h_{k}": int(v) for k, v in counts.items()})
    return row


def summarize(source, profiles, prev, events, history):
    summary = Counter(
        registered=len(profiles),
        watches=sum(map(len, profiles.values())),
        candidates=0,
        already_bought=0,
        users=0,
        censored=0,
    )
    # Fast rejection only. Detection walks timestamps in order and never uses
    # later evidence to move the start earlier.
    minima = {
        item: min((p for _, _, p, _ in rows if p), default=None)
        for item, rows in history.items()
    }
    totals = Counter()
    for owner, watches in profiles.items():
        log = events.get(owner, [])
        buys = {}
        for t, product, _, event in log:
            if event == "purchase":
                buys.setdefault(product, t)
        hits = []
        for item, anchor in watches.items():
            if not minima.get(item) or minima[item] * 100 > anchor * 95:
                continue
            hit = opportunity(owner, item, anchor, history[item])
            if hit is None:
                continue
            summary["candidates"] += 1
            if buys.get(item, END) <= hit.at:
                summary["already_bought"] += 1
                continue
            hits.append(hit)
        if hits:
            hit = min(hits)
            summary["users"] += 1
            if hit.at + DAY > END:
                summary["censored"] += 1
                continue
            totals.update(
                score(
                    owner,
                    hit,
                    prev.get(owner, -2 * DAY),
                    log,
                    history[str(hit.product)],
                )
            )
    return {"source": source, "sample": dict(summary), "activity": dict(totals)}


def validate(report):
    parent = json.loads(digest.OUT.read_bytes())
    cohorts = json.loads(OUT.with_name("quote-filter.json").read_bytes())
    pool.require(report.keys() == parent.keys())
    for month, result in report.items():
        sample, counts = result["sample"], result["activity"]
        prior = parent[month]
        pool.require(all(prior["source"][k] == v for k, v in result["source"].items()))
        if month in cohorts:
            cohort = cohorts[month]["source"]
            pool.require(sample["registered"] == cohort["people"])
            pool.require(sample["watches"] == cohort["watches"])
        pool.require(sample["registered"] >= sample["users"])
        pool.require(sample["users"] == sample["censored"] + counts["people"])
        pool.require(
            sample["watches"]
            <= prior["repeat"]["users"]["items"]
            + prior["repeat"]["missing_shop_reference"]
        )
        pool.require(
            sample["watches"]
            >= sample["candidates"]
            >= sample["candidates"] - sample["already_bought"]
            >= sample["users"]
        )
        pool.require(counts["people"] >= counts["quiet_30m"] >= counts["quiet_24h"])
        pool.require(counts["observable_48h"] >= counts["active_day2"])
        pool.require(counts["ready"] <= min(counts["unseen"], counts["quiet_30m"]))
        pending = counts["ready"]
        for m in WAITS:
            pool.require(
                counts["ready"]
                == sum(counts[f"{m}m_{k}"] for k in ("shop", "changed", "pending"))
            )
            pool.require(pending >= counts[f"{m}m_pending"])
            pending = counts[f"{m}m_pending"]
        previous = 0
        for hours in LIMITS:
            a = {
                k.split("_", 1)[1]: v
                for k, v in counts.items()
                if k.startswith(f"{hours}h_")
            }
            pool.require(
                counts["people"] >= a["prior_or_store"] >= a["store"] >= previous
            )
            previous = a["store"]
            pool.require(
                a["store"] >= max(a["category"], a["item"], a["store_before_change"])
            )
            pool.require(
                counts["people"] >= a["no_change"] >= a["supported"] >= a["strict"]
            )
            missing = counts["people"] - a["store"]
            pool.require(missing >= a["supported_absent"] >= a["strict_absent"])
            pool.require(
                a["strict"] >= a["strict_absent"] >= max(0, a["strict"] - a["store"])
            )
            pool.require(missing >= a["quiet_absent"] >= a["dormant_absent"])
            pool.require(
                missing >= a["later_absent"]
                and counts["active_day2"] >= a["later_absent"]
            )
            pool.require(a["quiet_absent"] == counts["people"] - a["prior_or_store"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    args = parser.parse_args()
    if args.folder:
        report = {
            month: summarize(*collect(args.folder, month)) for month in digest.CHECKSUMS
        }
        validate(report)
        OUT.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    else:
        report = json.loads(OUT.read_bytes())
        validate(report)
    for month, result in sorted(report.items()):
        a = result["activity"]
        print(month, a["people"], *(a[f"{h}h_store"] for h in LIMITS))


if __name__ == "__main__":
    main()

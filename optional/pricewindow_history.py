"""Public trailing-high lists for staggered subscriptions. No network or external writes."""

import argparse
import base64
import csv
import gzip
import hashlib
import json
import zlib
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from functools import lru_cache
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple

from optional import next_interest as source
from optional import pool_interest as pool

OUT = pool.REPORT.with_name("pricewindow-history.json")
STORES = ("oct", "nov", "dec", "jan", "feb", "electronics")
DAYS = 28
WINDOWS = (7, 14)
FLAGS = (
    "all",
    "adjacent",
    "last",
    "high7",
    "high14",
    "five7",
    "five14",
    "same",
    "rise",
    "gap",
)
FEEDS = FLAGS[:7] + ("changes", "delta7", "delta14")
cents = lru_cache(50000)(pool.cents)


def require(ok):
    if not ok:
        raise ValueError("Inconsistent staggered subscriptions")


def mark(values, t):
    value = values[t]
    if not value:
        return ()
    past = values[:t]
    prev = next((v for v in reversed(past) if v), 0)
    out = ["all"]
    if t and values[t - 1] > value:
        out.append("adjacent")
    if prev > value:
        out.append("last")
    for w in WINDOWS:
        peak = max(past[-w:], default=0)
        if value < peak:
            out.append(f"high{w}")
        if 100 * value <= 95 * peak:
            out.append(f"five{w}")
    if prev == value:
        out.append("same")
    if prev and prev < value:
        out.append("rise")
    if prev and not values[t - 1]:
        out.append("gap")
    return out


def registration(mask):
    views = mask & 16383
    if views.bit_count() < 2:
        return -1
    later = views & (views - 1)
    r = (later & -later).bit_length() - 1
    return -2 if (mask >> 14) & ((1 << (r + 1)) - 1) else r


class Signal(NamedTuple):
    offset: int
    count: int
    valid: int
    adjacent: int
    last: int
    high7: int
    high14: int
    five7: int
    five14: int
    same: int
    rise: int
    gap: int
    down: int
    cut5: int
    cut10: int


def evidence(series, masks, starts):
    rows = []
    for r, count in sorted(starts.items()):
        p = series[r]
        require(p > 0)
        goals = [
            sum(
                1 << (t - r - 1)
                for t in range(r + 1, r + 15)
                if series[t] and series[t] < p and 100 * series[t] <= pct * p
            )
            for pct in (100, 95, 90)
        ]
        relative = [(masks[key] >> (r + 1)) & 16383 for key in FLAGS]
        rows.append(Signal(r - min(starts), count, *relative, *goals))
    return tuple(rows)


def sample(catalog, viewers, stats, groups, public):
    start = defaultdict(Counter)
    for (_, item), mask in viewers.items():
        r = registration(mask)
        if r == -1:
            continue
        stats["repeat"] += 1
        if r == -2:
            stats["purchased"] += 1
        elif not catalog[item][r]:
            stats["conflict"] += 1
        else:
            stats["eligible"] += 1
            stats[f"registered{r + 1}"] += 1
            start[item][r] += 1
    stats["registeredProducts"] += len(start)
    stats["multipleDates"] += sum(len(c) > 1 for c in start.values())
    stats["multiplePrices"] += 0
    stats["differentPriceWatches"] += 0
    for item, cohorts in start.items():
        if len({catalog[item][r] for r in cohorts}) > 1:
            stats["multiplePrices"] += 1
            stats["differentPriceWatches"] += sum(cohorts.values())
    for item, raw in catalog.items():
        series = [v or 0 for v in raw]
        masks = Counter()
        retained = {7: 0, 14: 0}
        for t, value in enumerate(series):
            if t < 1:
                continue
            active = mark(series, t)
            if t == 1:
                active = ("changes",) if value else ()
            elif series[t - 1] != value:
                active = (*active, "changes")
            for key in active:
                masks[key] |= 1 << t
                if key in FEEDS:
                    # [[eight-character SKU, integer cents],...], with 0 signalling deletion.
                    public[t][key] += 1
                    public[t][key + "B"] += 14 + len(str(value))
            if t >= 2:
                for w in WINDOWS:
                    current = value if f"high{w}" in active else 0
                    if current != retained[w]:
                        public[t][f"delta{w}"] += 1
                        public[t][f"delta{w}B"] += 14 + len(str(current))
                        retained[w] = current
                public[t]["conflicting"] += int(raw[t] == 0)
                public[t]["tombstones"] += int(series[t - 1] > 0 and value == 0)
        if item in start:
            groups[evidence(series, masks, start[item])] += 1


def encode(groups):
    plain = json.dumps(sorted(groups.items()), separators=(",", ":")).encode()
    return {
        "sha256": hashlib.sha256(plain).hexdigest(),
        "masks": base64.b64encode(zlib.compress(plain, 9)).decode(),
    }


def decode(data):
    raw = zlib.decompress(base64.b64decode(data["masks"], validate=True))
    require(hashlib.sha256(raw).hexdigest() == data["sha256"])
    return [(tuple(Signal(*line) for line in group), k) for group, k in json.loads(raw)]


def archive(root, key):
    name, pin, *_ = source.SOURCES[key]
    path = root / Path(name).name
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == pin)
    dates = source.starts(key)
    index = {
        (first + timedelta(days=t)).isoformat(): (i, t)
        for i, first in enumerate(dates)
        for t in range(28)
    }
    catalogs = [defaultdict(lambda: [None] * DAYS) for _ in dates]
    owners = [{} for _ in dates]
    total = 0
    with gzip.open(path, "rt", encoding="utf8", newline="") as f:
        rows = csv.reader(f)
        require(next(rows) == pool.HEADER.split(","))
        for stamp, action, sku, _, _, _, price, owner, _ in rows:
            total += 1
            if action not in ("view", "purchase"):
                continue
            pos = index.get(stamp[:10])
            if not pos:
                continue
            i, t = pos
            product = int(sku)
            if action == "view":
                prices = catalogs[i][product]
                current = cents(price)
                prices[t] = current if prices[t] in (None, current) else 0
            if t < 14:
                k = int(owner), product
                owners[i][k] = owners[i].get(k, 0) | (
                    1 << (t + 14 * (action == "purchase"))
                )
    groups = Counter()
    stats = Counter(repeat=0, purchased=0, conflict=0, eligible=0)
    public = [Counter() for _ in range(DAYS)]
    for catalog, profiles in zip(catalogs, owners, strict=True):
        per_day = [Counter() for _ in range(DAYS)]
        sample(catalog, profiles, stats, groups, per_day)
        for t, counts in enumerate(per_day):
            for feed in FEEDS:
                if t >= 2 or (feed == "changes" and t == 1):
                    counts[feed + "B"] += 1 if counts[feed] else 2
            public[t].update(counts)
    return {
        "sha256": pin,
        "rows": total,
        "segments": len(dates),
        "counts": dict(stats),
        "daily": [dict(day) for day in public],
        "groups": encode(groups),
    }


def replay(root, workers):
    if workers == 1:
        return {key: archive(root, key) for key in STORES}
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("fork")
    ) as pool_:
        jobs = {k: pool_.submit(archive, root, k) for k in STORES}
        return {k: v.result() for k, v in jobs.items()}


PIN = "a5a12b9b74d7df790470c6d28e6da30485a243e0b5ec15c7e9935d2562e7da5f"


def verify_input(data):
    compact = {
        key: {**a, "groups": {"sha256": a["groups"]["sha256"]}}
        for key, a in data.items()
    }
    require(
        hashlib.sha256(json.dumps(compact, sort_keys=True).encode()).hexdigest() == PIN
    )
    for key, a in data.items():
        require(a["sha256"] == source.SOURCES[key][1])
        counts = a["counts"]
        require(
            counts["repeat"]
            == counts["eligible"] + counts["purchased"] + counts["conflict"]
        )
        require(
            counts["eligible"] == sum(counts[f"registered{t}"] for t in range(2, 15))
        )
        require(len(a["daily"]) == 28)


def wake(w, period, phase):
    return sum(1 << t for t in range(phase - 1, w, period))


def plan(groups, w, cut):
    # First aggregate coincident observations. For sharing we retain the relative
    # offset of each registration inside a product, never its identity or date.
    index = {}
    weights = []
    packed = Counter()
    limit = (1 << w) - 1
    for rows, multiple in groups:
        profile = []
        for r in rows:
            high, strict = (r.high7, r.five7) if w == 7 else (r.high14, r.five14)
            goal = {0: r.down, 5: r.cut5, 10: r.cut10}[cut]
            record = (
                r.valid & limit,
                high & limit,
                strict & limit,
                goal & limit,
                r.adjacent & limit,
                r.last & limit,
                r.same & limit,
                r.rise & limit,
                r.gap & limit,
            )
            idx = index.get(record)
            if idx is None:
                idx = index[record] = len(weights)
                weights.append(0)
                known, pub, deep, target, *_ = record
                require(not (target & ~pub or pub & ~known or deep & ~pub))
                require(not (cut >= 5 and target & ~deep))
            weights[idx] += r.count * multiple
            profile.append((r.offset, idx))
        packed[tuple(profile)] += multiple
    return tuple(index), weights, packed


def summarize(records, weights, packed, allowed):
    active = known = published = direct = shared = shared_known = shared_high = 0
    daily = hit = late = slip = after_gap = gap_drop = same = rise = 0
    adjacent = last = strict = adj_late = last_late = strict_late = 0
    masks = []
    for (valid, high, five, goal, adj, recent, unchanged, up, gap), mult in zip(
        records, weights, strict=True
    ):
        possible = allowed & goal
        first = possible & -possible
        live = allowed & ((2 * first) - 1)
        valid_now = live & valid
        published_now = live & high
        masks.append((live, valid_now, published_now))
        active += live.bit_count() * mult
        known += valid_now.bit_count() * mult
        published += published_now.bit_count() * mult
        direct += (live & adj).bit_count() * mult
        if goal:
            daily += mult
        if not first:
            continue
        hit += mult
        start = goal & -goal
        if first > start:
            late += mult
            slip += (first.bit_length() - start.bit_length()) * mult
        if first & gap:
            after_gap += mult
        if first & adj:
            adjacent += mult
        elif possible & adj:
            adj_late += mult
        if first & recent:
            last += mult
            if first & gap:
                gap_drop += mult
        elif possible & recent:
            last_late += mult
        if first & unchanged:
            same += mult
        if first & up:
            rise += mult
        if first & five:
            strict += mult
        elif possible & five:
            strict_late += mult
    for profile, multiple in packed.items():
        live = observed = advertised = 0
        for offset, i in profile:
            a, b, c = masks[i]
            live |= a << offset
            observed |= b << offset
            advertised |= c << offset
        shared += live.bit_count() * multiple
        shared_known += observed.bit_count() * multiple
        shared_high += advertised.bit_count() * multiple
    require(adjacent + gap_drop == last and last + same + rise == hit)
    require(
        active >= known >= published >= hit and known >= shared_known >= shared_high
    )
    require(active >= shared >= shared_known and daily >= hit >= late)
    require(adjacent + adj_late <= last + last_late <= hit)
    return {
        "daily": daily,
        "first": hit,
        "delayed": late,
        "lagDays": slip,
        "lost": daily - hit,
        "adjacent": [adjacent, adj_late, hit - adjacent - adj_late],
        "last": [last, last_late, hit - last - last_late],
        "five": [strict, strict_late, hit - strict - strict_late],
        "afterGap": after_gap,
        "gapDrop": gap_drop,
        "same": same,
        "rise": rise,
        "reads": active,
        "known": known,
        "published": published,
        "adjacentRows": direct,
        "sharedReads": shared,
        "sharedKnown": shared_known,
        "sharedPublished": shared_high,
    }


def study(data):
    groups = decode(data["groups"])
    counts = data["counts"]
    require(sum(k for _, k in groups) == counts["registeredProducts"])
    out = {}
    for w in WINDOWS:
        public = Counter({key: 0 for key in (*FEEDS, "tombstones", "conflicting")})
        for day in data["daily"][: 14 + w]:
            public.update(day)
        cases = {}
        for cut in (0, 5, 10):
            records, weights, packed = plan(groups, w, cut)
            require(sum(weights) == counts["eligible"])
            for period in (1, 3, 7):
                for phase in range(1, period + 1):
                    row = summarize(records, weights, packed, wake(w, period, phase))
                    if cut >= 5:
                        require(row["five"] == [row["first"], 0, 0])
                    if period == 1:
                        require(row["delayed"] == row["lost"] == 0)
                    require(row["sharedPublished"] <= public[f"high{w}"])
                    cases[f"{cut}-{period}-{phase}"] = row
        main = cases["5-1-1"]
        overhead = counts["eligible"] + main["first"]
        base = public[f"high{w}"] + overhead
        costs = {
            "allPlus": public["all"] + overhead,
            "windowPlus": base,
            "unknownPlus": base + main["reads"] - main["known"],
            "absentPlus": base + main["reads"] - main["published"],
            "directPlus": main["reads"] + overhead,
            "sharedPlus": main["sharedReads"] + overhead,
        }
        out[str(w)] = {"public": dict(public), "cases": cases, "costs": costs}
    return out


def report(data):
    verify_input(data)
    return {"inputs": data, "samples": {key: study(data[key]) for key in STORES}}


def canonical(x):
    return (json.dumps(x, separators=(",", ":"), sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archives", type=Path)
    cli.add_argument("--workers", type=int, choices=(1, 2, 3), default=1)
    cli.add_argument("--record", action="store_true")
    args = cli.parse_args()
    data = (
        replay(args.archives, args.workers)
        if args.archives
        else json.loads(OUT.read_bytes())["inputs"]
    )
    result = report(data)
    if args.record:
        OUT.write_bytes(canonical(result))
    require(OUT.read_bytes() == canonical(result))
    for sample, row in result["samples"].items():
        print(sample, row["14"]["cases"]["5-1-1"], row["14"]["costs"])

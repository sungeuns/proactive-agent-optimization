"""Retail campaign cutoffs and queue sensitivity, from pinned noncommercial panels."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from . import catch_clock_retail as prior

ROOT = prior.ROOT
OUT = ROOT / "results/measured/catch-renew-clock-data.json"
REFERENCE = "07580dceb48c6237ece794f01b303a546cd21cd3046e8acc13aa32d8225a3edd"
PIN = "9f3d7a501ff6eba84dfd03465fa6d1f28d619d515f9ca785d9e9f742417347aa"
DAY = 86400
PACES = (1, 10, 60)
RESTARTS = {"noon": DAY // 2, "last300": DAY - 300, "last60": DAY - 60, "sum": None}
MODES = (
    "first",
    "backlog",
    "backlogExclusive",
    "backlogInclusive",
    "personalFirst",
    "personalBacklog",
)
ARMS = ("sku", "reverse", "calendar", "timed")
SOURCE = "https://www.kaggle.com/datasets/erlichsefi/israeli-supermarkets-2024"
LICENSE = "https://creativecommons.org/licenses/by-nc-sa/3.0/igo/"


def require(ok):
    if not ok:
        raise ValueError("Retail replay mismatch")


def metadata():
    require(prior.digest(prior.OUT) == REFERENCE)
    d = json.loads(prior.OUT.read_bytes())
    return {k: v["0"] for b in ("base", "repeat") for k, v in d[b]["series"].items()}


def sources():
    mark = f'\nPIN = "{PIN}"'.encode()
    raw = Path(__file__).read_bytes()
    require(raw.count(mark) == 1)
    return {
        "script": hashlib.sha256(raw.replace(mark, b'\nPIN = ""')).hexdigest(),
        "retail": REFERENCE,
        "files": {
            n: prior.digest(ROOT / "optional" / (n + ".py"))
            for n in (
                "catch_clock_retail",
                "nativehistory",
                "activation_history",
                "shift_history",
                "shift_history_detail",
                "return_history",
            )
        },
        "credit": {
            "source": SOURCE,
            "license": LICENSE,
            "author": "erlichsefi / Open Israeli Supermarkets",
            "changes": "Aggregate clock granularity audit and hypothetical single-item verification queues for lower advertised amounts, noncommercial research only.",
        },
    }


class Capture(prior.nativehistory.Capture):
    def __init__(self):
        super().__init__()
        self.hours = {}

    def clear(self):
        super().clear()
        self.hours.clear()

    def add(self, row):
        key = row["chainid"], row["storeid"], row["promotionid"]
        if key not in self:
            raw = row["promotionendhour"]
            if raw == "''":
                self.hours[key] = None
            else:
                hour, _, frac = raw.partition(".")
                require(len(hour) == 8 and not frac.strip("0"))
                h, m, s = map(int, hour.split(":"))
                require(0 <= h < 24 and 0 <= m < 60 and 0 <= s < 60)
                self.hours[key] = h * 3600 + m * 60 + s
        super().add(row)


def hour_code(h):
    return (
        "missing"
        if h is None
        else "last"
        if h == DAY - 1
        else "midnight"
        if not h
        else "intraday"
    )


def snapshot(path, entry):
    cap = Capture()
    day, valid, audit = prior.nativehistory.h.read(path, cap)
    require([str(day), audit["sha256"], audit["bytes"]] == entry[1:])
    stores = {key[:2] for key in valid}
    products = defaultdict(set)
    counts = Counter()
    for key, offer in valid.items():
        h = cap.hours[key]
        counts[hour_code(h)] += 1
        if not offer.start <= day <= offer.end:
            continue
        for sku, price in cap[key].items():
            x = price * 10000
            require(int(x) == x > 0)
            products[(*key[:2], sku)].add((int(x), key[2], offer.start, offer.end, h))
    return day, stores, products, counts


def cutoff(day, end, hour, mode):
    days = (end - day).days
    if hour is None:
        hour = DAY if mode == "backlogInclusive" else 0
    return days * DAY + hour


def first_events(products, base, day, joined, seen, mode):
    """A day is one independent possible wake following enrollment for backlog."""
    n = Counter()
    queues = defaultdict(dict)
    for key in products.keys() & base.keys():
        candidates = [
            r
            for r in products[key]
            if (
                r[3] > day
                if mode == "backlogExclusive"
                else cutoff(day, r[3], r[4], mode) > 0
            )
        ]
        if len(candidates) != 1:
            n["ambiguous"] += int(bool(candidates))
            continue
        price, _, start, end, hour = candidates[0]
        if price >= base[key] or start <= joined:
            continue
        if mode == "first":
            if key in seen:
                continue
            seen.add(key)
        due = cutoff(day, end, hour, mode)
        n["offers"] += 1
        n[hour_code(hour)] += 1
        n["withinDay"] += int(due <= DAY)
        queues[key[:2]][key[2]] = (end, due)
    return n, queues


def orders(batch):
    skus = sorted(batch)
    return {
        "sku": skus,
        "reverse": skus[::-1],
        "calendar": sorted(skus, key=lambda k: batch[k][0]),
        "timed": sorted(skus, key=lambda k: batch[k][1]),
    }


def score(batch):
    """Surviving candidates summed across each possible integer wake second."""
    n = Counter()
    n["queues"] = 1
    n["many"] = int(len(batch) > 1)
    n["distinct"] = int(len({x[1] for x in batch.values()}) > 1)
    n["sameDayDifferentHour"] = int(
        len({x[1] for x in batch.values()}) > len({x[0] for x in batch.values()})
    )
    for arm, order in orders(batch).items():
        for pace in PACES:
            counts = {k: 0 for k in RESTARTS}
            for i, key in enumerate(order, 1):
                room = max(0, min(DAY, batch[key][1] - i * pace))
                for tag, restart in RESTARTS.items():
                    counts[tag] += room if restart is None else int(restart < room)
            for tag, x in counts.items():
                n[f"{arm}_{pace}_{tag}"] = x
    return n


def group_of(base):
    """Split each enrollment list into fixed groups before observing drops."""
    shops = defaultdict(list)
    for key in base:
        shops[key[:2]].append(key)

    def rank(key):
        return hashlib.sha256(("watch-20|" + "|".join(key)).encode()).digest(), key

    return {
        key: i // 20
        for shop in shops.values()
        for i, key in enumerate(sorted(shop, key=rank))
    }


def personal(batches, groups):
    queues = defaultdict(dict)
    for shop, batch in batches.items():
        for sku, value in batch.items():
            queues[shop, groups[(*shop, sku)]][sku] = value
    return queues


def cohort(job):
    name, paths, meta = job
    first = date.fromisoformat(meta["days"][0][1])
    seen = set()
    coverage = Counter()
    metrics = {k: Counter() for k in MODES}
    for j, (path, entry) in enumerate(zip(paths, meta["days"], strict=True)):
        day, stores, products, hours = snapshot(path, entry)
        coverage.update(hours)
        if not j:
            base = {}
            for k, rows in products.items():
                eligible = [r[0] for r in rows if r[3] > day]
                if len(eligible) == 1:
                    base[k] = eligible[0]
            require(len(base) == meta["counts"]["watch"] and day == first)
            shops = {k[:2] for k in base}
            groups = group_of(base)
            missing = 0
        else:
            missing += len(shops - stores)
            for mode in MODES[:4]:
                metric = metrics[mode]
                counts, batches = first_events(products, base, day, first, seen, mode)
                metric.update(counts)
                for q in batches.values():
                    metric.update(score(q))
                if mode in ("first", "backlog"):
                    subset = metrics["personal" + mode.title()]
                    subset.update(counts)
                    for q in personal(batches, groups).values():
                        subset.update(score(q))
    require(missing == meta["counts"].get("missing", 0))
    return name, {
        "panels": len(paths),
        "shops": len(shops),
        "missing": missing,
        "watches": len(base),
        "hours": coverage,
        "runs": metrics,
    }


def raw_data():
    jobs = []
    groups = prior.files()
    for name, meta in metadata().items():
        if name in groups:
            paths = [p for _, p, _ in groups[name]]
        else:
            paths = [
                ROOT / "artifacts/clock-sample" / f"{prior.LABELS[name]}-{r[0]}.csv"
                for r in meta["days"]
            ]
        jobs.append((name, paths, meta))
    jobs.sort(key=lambda t: -sum(v[3] for v in t[2]["days"]))
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        return dict(pool.map(cohort, jobs))


def roll(rows):
    total = {}
    for r in rows:
        for key, val in r.items():
            if isinstance(val, dict):
                total[key] = roll([total.get(key, {}), val])
            else:
                require(type(val) is int and val >= 0)
                total[key] = total.get(key, 0) + val
    return total


def construct(data):
    return {
        "sources": sources(),
        "series": data,
        "all": roll(data.values()),
    }


def check_rollup(obj):
    require(obj["sources"] == sources())
    require(obj["all"] == roll(obj["series"].values()))
    ref = metadata()
    require(obj["series"].keys() == ref.keys())
    require(obj["all"]["panels"] == 102)
    for k, v in obj["series"].items():
        m = ref[k]
        require(v["panels"] == len(m["days"]))
        require(
            v["shops"] == m["stores"]
            and v["watches"] == m["counts"]["watch"]
            and v["missing"] == m["counts"].get("missing", 0)
        )
        clocks = ("intraday", "midnight", "last", "missing")
        require(set(v["runs"]) == set(MODES) and set(v["hours"]) <= set(clocks))
        first = v["runs"]["first"].get("offers", 0)
        require(
            first <= v["watches"] and first <= v["runs"]["backlog"].get("offers", 0)
        )
        for mode in ("first", "backlog"):
            one = Counter(v["runs"][mode])
            small = Counter(v["runs"]["personal" + mode.title()])
            require(
                one["offers"] == small["offers"]
                and one["withinDay"] == small["withinDay"]
                and one["queues"] <= small["queues"]
            )
            require(
                all(
                    small[f"{arm}_{pace}_{tag}"] >= one[f"{arm}_{pace}_{tag}"]
                    for arm in ARMS
                    for pace in PACES
                    for tag in RESTARTS
                )
            )
        for stats in v["runs"].values():
            row = Counter(stats)
            n = row["offers"]
            require(row["distinct"] <= row["many"] <= row["queues"] <= n)
            require(row["sameDayDifferentHour"] <= row["distinct"])
            require(sum(row[tag] for tag in clocks) == n and row["withinDay"] <= n)
            for arm in ARMS:
                for pace in PACES:
                    rates = {tag: row[f"{arm}_{pace}_{tag}"] for tag in RESTARTS}
                    require(rates["last60"] <= rates["last300"] <= rates["noon"] <= n)
                    require(rates["sum"] <= n * DAY)
                    for tag, x in rates.items():
                        require(x <= row[f"{arm}_1_{tag}"])
                        if not row["sameDayDifferentHour"] and arm == "timed":
                            require(x == row[f"calendar_{pace}_{tag}"])


def encode(data):
    return json.dumps(data, sort_keys=True, indent=2).encode() + b"\n"


def audit(raw):
    require(hashlib.sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    check_rollup(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", action="store_true", help="Replay 102 local noncommercial archives"
    )
    args = parser.parse_args()
    archive = OUT.read_bytes()
    all_runs = audit(archive)["all"]
    if args.raw:
        require(encode(construct(raw_data())) == archive)
    print(
        "Retail panels",
        all_runs["panels"],
        "watches",
        all_runs["watches"],
        "first cuts",
        all_runs["runs"]["first"].get("offers", 0),
    )


if __name__ == "__main__":
    main()

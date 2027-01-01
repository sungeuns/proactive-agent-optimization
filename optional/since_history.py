"""Aggregate-only access and cursor replay for public price files. No networking."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from multiprocessing import get_context
from pathlib import Path

from optional import pricewindow_history as prior

OUT = prior.OUT.with_name("since-history.json")
PIN = "8c45eeb5b2270b6ff2ef56bce9bc73b7494250af5c951cbc5a57b1e639f2d5d8"
MODES = ("daily", "3-1", "3-2", "3-3", "seen", "other")
BAD = sum(1 << (t - 1) for t in (5, 10, 15, 20, 25))
W = 14
DAILY = ("all", "high")
PAIRS = ("registration", "wide", "narrow", "diff", "lowDiff")
COMPARISONS = (*DAILY, *PAIRS, "reset", "hybrid", "partition")
DATES = tuple(range(2, 28))
SLOTS = tuple((a, t) for t in DATES for a in range(max(1, t - W), t))


def require(v):
    if not v:
        raise ValueError("Inconsistent cursor replay")


def publication(catalog):
    """Count per file, including the whole shop's unrelated and empty files."""
    totals = {b: Counter() for b in (*DAILY, *PAIRS)}
    for values in catalog.values():
        raw = [v or 0 for v in values]
        lower = [
            v if 0 < v < max(raw[max(0, t - W) : t], default=0) else 0
            for t, v in enumerate(raw)
        ]
        for t in DATES:
            x = raw[t]
            high = lower[t]
            if x:
                totals["all"][t] += 1
            if high:
                totals["high"][t] += 1
            peak = raw[0] if t <= W else 0
            for a in range(max(1, t - W), t):
                key = (a, t)
                prev = raw[a]
                peak = max(peak, prev)
                if x != prev:
                    totals["diff"][key] += 1
                if high != lower[a]:
                    totals["lowDiff"][key] += 1
                if high:
                    if prev > x:
                        totals["registration"][key] += 1
                    if not prev or x < prev:
                        totals["wide"][key] += 1
                        if x < peak:
                            totals["narrow"][key] += 1
    return {
        k: [v[t] for t in (DATES if k in DAILY else SLOTS)] for k, v in totals.items()
    }


def register(catalog, profiles):
    agents = defaultdict(list)
    for (user, item), mask in profiles.items():
        r = prior.registration(mask)
        if r >= 1 and catalog[item][r]:
            agents[user].append((item, r))
    return agents


def checks(r, user, item, visits):
    horizon = ((1 << W) - 1) << (r + 1)
    any_seen = other = 0
    for t in range(r + 1, r + W + 1):
        sku = visits.get((user << 5) | t)
        if sku is not None:
            any_seen |= 1 << t
            if sku != item:
                other |= 1 << t
    return (
        horizon,
        *(prior.wake(W, 3, phase) << (r + 1) for phase in (1, 2, 3)),
        any_seen,
        other,
    )


def first(mask):
    return mask & -mask


def file_map():
    return {
        name: Counter()
        for name in ("days", "reg", "since", "changes", "initial", "recent")
    }


def run_profiles(agents, catalog, visits):
    logs = {mode: (Counter(), file_map()) for mode in MODES}
    for user, watches in agents.items():
        tasks = []
        for item, r in watches:
            raw = catalog[item]
            valid = [x or 0 for x in raw]
            cap = (valid[r] * 95) // 100
            goal = sum(1 << t for t in range(r + 1, r + W + 1) if 0 < valid[t] <= cap)
            tasks.append((r, valid, goal, checks(r, user, item, visits)))
        for idx, mode in enumerate(MODES):
            counts, files = logs[mode]
            days = set()
            reg = set()
            since = set()
            for r, prices, goal, access in tasks:
                wake = access[idx]
                normal = first(goal & wake)
                blackout = first(goal & wake & ~BAD)
                counts["watches"] += 1
                counts["eligibleDaily"] += bool(goal)
                counts["noWake"] += not wake
                if normal:
                    counts["eligible"] += 1
                    counts["delayed"] += normal != first(goal)
                    counts["daysLate"] += normal.bit_length() - first(goal).bit_length()
                    counts["affected"] += bool(normal & BAD)
                    counts["outageLost"] += not blackout
                    counts["outageDelayed"] += blackout > normal
                    if blackout:
                        counts["outageDays"] += (
                            blackout.bit_length() - normal.bit_length()
                        )
                a = backup = r
                while wake:
                    next_bit = first(wake)
                    t = next_bit.bit_length() - 1
                    wake -= next_bit
                    if not normal or next_bit <= normal:
                        days.add(t)
                        reg.add((r, t))
                        since.add((a, t))
                        counts["direct"] += 1
                        counts["firstRead"] += a == r
                        counts["emptyPrior"] += not prices[a]
                        counts["emptyToday"] += not prices[t]
                        if next_bit == normal:
                            require(qualifies(prices, r, a, t))
                            counts["matched"] += 1
                            counts["matchedEmptyPrior"] += not prices[a]
                        a = t
                    if not next_bit & BAD:
                        if next_bit == blackout:
                            require(qualifies(prices, r, backup, t))
                            counts["afterOutage"] += 1
                            break
                        backup = t
            counts["users"] += 1
            counts["activeUsers"] += bool(days)
            files["days"].update(days)
            files["reg"].update(reg)
            files["since"].update(since)
            files["recent"].update(days - {t for a, t in since if a != t - 1})
            previous = None
            for t in sorted(days):
                if previous is None or t - previous > W:
                    files["initial"][t] += 1
                else:
                    files["changes"][previous, t] += 1
                previous = t
    return {
        mode: {
            "counts": dict(counts),
            "demand": {
                name: [
                    int(rows[t])
                    for t in (DATES if name in ("days", "initial", "recent") else SLOTS)
                ]
                for name, rows in books.items()
            },
        }
        for mode, (counts, books) in logs.items()
    }


def qualifies(values, r, a, t):
    x = values[t]
    return (
        t - W <= r <= a < t
        and 0 < x < values[r]
        and (not values[a] or x < values[a])
        and x < max(values[max(0, t - W) : a + 1])
    )


def archive(root, k):
    rel, pin, *_ = prior.source.SOURCES[k]
    path = root / Path(rel).name
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == pin)
    windows = prior.source.starts(k)
    index = {
        (anchor + timedelta(days=t)).isoformat(): (i, t)
        for i, anchor in enumerate(windows)
        for t in range(28)
    }
    panels = [(defaultdict(lambda: [None] * 28), {}, {}) for _ in windows]
    with gzip.open(path, "rt", newline="", encoding="utf8") as f:
        reader = csv.reader(f)
        require(next(reader) == prior.pool.HEADER.split(","))
        for timestamp, action, sku, _, _, _, amount, owner, _ in reader:
            if action not in ("view", "purchase"):
                continue
            where = index.get(timestamp[:10])
            if where is None:
                continue
            i, t = where
            catalog, profiles, visits = panels[i]
            user, item = int(owner), int(sku)
            if t < 14:
                profiles[user, item] = profiles.get((user, item), 0) | (
                    1 << (t + 14 * (action == "purchase"))
                )
            if action == "view":
                p = prior.cents(amount)
                old = catalog[item][t]
                catalog[item][t] = p if old in (None, p) else 0
                # Negative sentinel for two or more distinct products on that day.
                require(item >= 0)
                key = (user << 5) | t
                if visits.get(key) != -1:
                    visits[key] = item if visits.get(key, item) == item else -1
    samples = []
    for catalog, profiles, visits in panels:
        agents = register(catalog, profiles)
        profiles.clear()
        logs = run_profiles(agents, catalog, visits)
        visits.clear()
        samples.append({"files": publication(catalog), "modes": logs})
        catalog.clear()
    return samples


def replay(root, workers):
    if workers == 1:
        return {k: archive(root, k) for k in prior.STORES}
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("fork")
    ) as pool:
        jobs = {k: pool.submit(archive, root, k) for k in prior.STORES}
        return {k: v.result() for k, v in jobs.items()}


STUDY = "628a6d853916a88eacfdaedf9c09b95edb95648f6c8c1ab788e6dbf3baa06bfc"


def books(entries, demand):
    require(len(entries) == len(demand))
    costs = Counter()
    for size, readers in zip(entries, demand, strict=True):
        require(
            type(size) is int and size >= 0 and type(readers) is int and readers >= 0
        )
        costs["variants"] += 1
        costs["prepared"] += size
        costs["used"] += readers > 0
        costs["origin"] += size if readers else 0
        costs["deliveries"] += readers
        costs["received"] += size * readers
    return costs


def costs(entries, demand):
    result = {}
    for key in DAILY:
        result[key] = books(entries[key], demand["days"])
    result["registration"] = books(entries["registration"], demand["reg"])
    for key in ("wide", "narrow"):
        result[key] = books(entries[key], demand["since"])
    for key, cold in (("diff", "all"), ("lowDiff", "high")):
        prefill = books(entries[cold], demand["initial"])
        combined = books(entries[key], demand["changes"])
        combined.update(prefill)
        combined["coldFiles"] = prefill["deliveries"]
        combined["coldRows"] = prefill["received"]
        result[key] = combined
    initial = [
        n if BAD & (1 << t) else 0 for t, n in zip(DATES, demand["days"], strict=True)
    ]
    ok = [
        0 if BAD & (1 << t) else n
        for (_, t), n in zip(SLOTS, demand["since"], strict=True)
    ]
    fallback = books(entries["high"], initial)
    reset = books(entries["narrow"], ok)
    reset.update(fallback)
    reset["recoveryFiles"] = fallback["deliveries"]
    reset["recoveryRows"] = fallback["received"]
    result["reset"] = reset
    yesterday = [
        size
        for size, (a, t) in zip(entries["narrow"], SLOTS, strict=True)
        if a == t - 1
    ]
    common = [n - r for n, r in zip(demand["days"], demand["recent"], strict=True)]
    special = books(yesterday, demand["recent"])
    hybrid = books(entries["high"], common)
    hybrid.update(special)
    hybrid["recentFiles"] = special["deliveries"]
    hybrid["recentRows"] = special["received"]
    hybrid["recentUsed"] = special["used"]
    require(hybrid["deliveries"] == result["high"]["deliveries"])
    require(hybrid["received"] <= result["high"]["received"])
    result["hybrid"] = hybrid
    # Every active user gets the front part. Only those needing the original
    # 14-day view also request the disjoint remainder for the same day.
    remainder = [
        full - part for full, part in zip(entries["high"], yesterday, strict=True)
    ]
    split = books(yesterday, demand["days"])
    tail = books(remainder, common)
    split.update(tail)
    split["extraFiles"] = tail["deliveries"]
    split["tailUsed"] = tail["used"]
    split["tailOrigin"] = tail["origin"]
    split["tailRows"] = tail["received"]
    split["emptyTailRequests"] = sum(
        uses for uses, size in zip(common, remainder, strict=True) if size == 0
    )
    require(split["received"] == hybrid["received"])
    require(split["deliveries"] == 2 * hybrid["deliveries"] - hybrid["recentFiles"])
    require(split["origin"] <= result["high"]["origin"])
    result["partition"] = split
    return result


def study(samples, prior_result):
    result = {}
    for mode in MODES:
        cnt = Counter()
        sizes = {key: Counter() for key in COMPARISONS}
        for sample in samples:
            files = sample["files"]
            require(
                all(
                    x <= y <= z
                    for x, y, z in zip(
                        files["registration"],
                        files["narrow"],
                        files["wide"],
                        strict=True,
                    )
                )
            )
            raw = sample["modes"][mode]
            cnt.update(raw["counts"])
            for k, v in costs(files, raw["demand"]).items():
                sizes[k].update(v)
        require(cnt["matched"] == cnt["eligible"] <= cnt["eligibleDaily"])
        require(cnt["eligible"] == cnt["afterOutage"] + cnt["outageLost"])
        require(cnt["affected"] == cnt["outageDelayed"] + cnt["outageLost"])
        ref = prior_result["cases"][
            "5-1-1"
            if mode == "daily"
            else "5-3-" + mode[-1]
            if mode.startswith("3")
            else "5-1-1"
        ]
        if mode in MODES[:4]:
            require(
                ref["first"] == cnt["eligible"] and ref["delayed"] == cnt["delayed"]
            )
            require(
                ref["reads"] == cnt["direct"]
                and ref["known"] == cnt["direct"] - cnt["emptyToday"]
            )
        require(ref["daily"] == cnt["eligibleDaily"])
        require(sizes["all"]["prepared"] == prior_result["public"]["all"])
        require(sizes["high"]["prepared"] == prior_result["public"]["high14"])
        require(
            sizes["diff"]["deliveries"]
            == sizes["lowDiff"]["deliveries"]
            == sizes["all"]["deliveries"]
        )
        require(
            sizes["high"]["deliveries"]
            <= sizes["narrow"]["deliveries"]
            <= cnt["direct"]
        )
        require(sizes["narrow"]["received"] <= sizes["wide"]["received"])
        cnt["missedDaily"] = cnt["eligibleDaily"] - cnt["eligible"]
        result[mode] = {
            "outcomes": dict(cnt),
            "costs": {k: dict(v) for k, v in sizes.items()},
        }
    return result


def canonical(x):
    return (json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n").encode()


def report(inputs):
    require(
        hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest() == STUDY
    )
    before = prior.OUT.read_bytes()
    require(hashlib.sha256(before).hexdigest() == PIN)
    old = json.loads(before)
    return {
        "prior": PIN,
        "inputs": inputs,
        "samples": {
            k: study(items, old["samples"][k]["14"]) for k, items in inputs.items()
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    cli.add_argument("--archives", type=Path)
    cli.add_argument("--workers", type=int, choices=(1, 2), default=1)
    args = cli.parse_args()
    data = (
        replay(args.archives, args.workers)
        if args.archives
        else json.loads(OUT.read_bytes())["inputs"]
    )
    output = report(data)
    if args.record:
        OUT.write_bytes(canonical(output))
    require(OUT.read_bytes() == canonical(output))
    for mode, row in output["samples"]["nov"].items():
        print(
            mode,
            row["outcomes"]["eligible"],
            *[row["costs"][key]["received"] for key in COMPARISONS],
        )

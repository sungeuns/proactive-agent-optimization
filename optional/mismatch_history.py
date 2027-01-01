"""Offline paired comparison of extra cart checks after a mismatched public hint."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from optional import unsignalled_history as source
from optional import url_history as appliances

OUT = source.REPORT.with_name("mismatch-history.json")
MODES = ("auto", "amount", "side", "second", "catchup", "last", "changed", "direct")
TRIALS = {
    **{f"lag{t * 6}": (t, 4, "all", False) for t in (0, 1, 2, 4, 8)},
    "frequent": (1, 1, "all", False),
    "sparse": (1, 8, "all", False),
    "noise": (1, 4, "all", True),
    "noise_only": (0, 4, "all", True),
    "fixed": (1, 4, "none", False),
    "selected": (1, 4, "selected", False),
    "selected_noise": (1, 4, "selected", True),
}


def require(ok):
    if not ok:
        raise ValueError("Inconsistent public hint replay")


def labels(line, cap):
    crossed = False
    episode = 0
    dense = [0]
    for price in line[1:]:
        if price:
            now = price <= cap
            episode += int(now and not crossed)
            crossed = now
        dense.append(episode if price and crossed else 0)
    return dense, episode


def simulate(visits, cap, mode, initial=None):
    # Initial above-cap enrollment quote and matching initial public value cost one.
    used = 1
    inside = diff = side = False
    previous = initial
    last_public = last_cart = initial
    missed = extra = 0
    hits = []
    for index, (page, current, episode) in enumerate(visits):
        final = mode == "last" and not inside and index + 1 == len(visits)
        if not page and not final:
            continue
        baseline = bool(page) and (page <= cap) != inside
        changed = previous != page
        previous = page
        check = (
            baseline
            or final
            or mode == "direct"
            or (
                changed
                and (
                    mode == "changed"
                    or mode == "amount"
                    and diff
                    or mode == "side"
                    and side
                    or mode == "second"
                    and len(hits) == 1
                    and not inside
                    and diff
                    or mode == "catchup"
                    and len(hits) == 1
                    and not inside
                    and last_public > last_cart > cap
                    and page == last_cart
                )
            )
        )
        if not check:
            continue
        used += 1
        extra += not baseline
        if not current:
            missed += 1
        else:
            last_public, last_cart = page, current
            diff = page != current
            side = (page <= cap) != (current <= cap)
            below = current <= cap
            if below and not inside:
                hits.append(episode)
            inside = below
        if used >= 4 or len(hits) >= 2:
            break
    return used, missed, extra, hits


def empty():
    return {
        "reference": Counter(),
        "methods": {m: Counter() for m in MODES},
        "paired": {m: Counter() for m in MODES[1:]},
    }


def add(panel, line, base, cap, times, lag, noise, n):
    dense, num = labels(line, cap)
    observations = []
    for t in times:
        old = line[t - lag] if t - lag > 0 else base
        if old and noise and t - lag > 0:
            old += 25 if ((t - lag - 1) // 4) % 2 else 50
        observations.append((old, line[t], dense[t]))
    ref = panel["reference"]
    ref["first"] += n * (num >= 1)
    ref["second"] += n * (num >= 2)
    ref["seen_first"] += n * any(t[2] == 1 for t in observations)
    ref["seen_second"] += n * any(t[2] == 2 for t in observations)
    prior = False
    over = False
    for _, current, episode in observations:
        prior |= episode == 1
        over |= prior and current > cap
        if episode == 2 and over:
            ref["reachable_both"] += n
            break
    for mode, row in panel["methods"].items():
        used, missed, extra, hits = simulate(observations, cap, mode, base)
        both = 1 in hits and 2 in hits
        row["carts"] += used * n
        row["unknown"] += missed * n
        row["additional"] += extra * n
        row["first"] += (1 in hits) * n
        row["second"] += (2 in hits) * n
        row["both"] += both * n
        row["two_alerts"] += (len(hits) == 2) * n
        row["alerts"] += len(hits) * n
        row["exhausted"] += (used == 4) * n
        if mode == "auto":
            before = (both, 1 in hits, 2 in hits, len(hits))
        else:
            pair = panel["paired"][mode]
            for key, was, now in zip(
                ("both", "first", "second", "alerts"),
                before,
                (both, 1 in hits, 2 in hits, len(hits)),
                strict=True,
            ):
                pair[key + "_add"] += max(0, now - was) * n
                pair[key + "_loss"] += max(0, was - now) * n


def month_rows(root, month):
    # Unlike the preceding loader, retain even high-only baskets for cost comparisons.
    path = root / (month + ".csv.gz")
    with path.open("rb") as raw:
        require(
            hashlib.file_digest(raw, "sha256").hexdigest()
            == source.lead.board.MONTHS[month]
        )
    seen = defaultdict(dict)
    days = [{} for _ in range(10)]
    slots = [{} for _ in range(source.N + 1)]
    with gzip.open(path, "rt", newline="") as handle:
        rows = csv.reader(handle)
        require(next(rows) == source.lead.pool.HEADER.split(","))
        for stamp, event, item, _, _, _, value, owner, _ in rows:
            d = int(stamp[8:10])
            if d > 27 or event != "view" and not (d <= 10 and event == "purchase"):
                continue
            key = int(item)
            if d <= 10:
                owned = seen[int(owner)]
                owned[key] = owned.get(key, 0) | (
                    1024 if event == "purchase" else 1 << (d - 1)
                )
            if event == "view":
                price = source.lead.pool.cents(value)
                if d <= 10:
                    source.merge(days[d - 1], key, price)
                if d >= 10:
                    t = (d - 11) * 4 + int(stamp[11:13]) // 6 + 1
                    if t >= 0:
                        source.merge(slots[t], key, price)
    paths = {}
    active = Counter()
    for owner, items in seen.items():
        phase = source.lead.pool.assignment("unsignalled", owner)[1]
        for key, bits in items.items():
            if bits >= 1024 or bits.bit_count() < 2:
                continue
            base = days[bits.bit_length() - 1][key]
            cap = source.amount(base, 0) * 95 // 100
            if not base or 0 < source.amount(days[-1].get(key, 0), 0) <= cap:
                continue
            if key not in paths:
                paths[key] = tuple(slot.get(key, 0) for slot in slots)
            flag = source.lead.pool.assignment("unsignalled-products", key)[0] < 5
            active[phase, (base, cap, paths[key], flag)] += 1
    return active


def online():
    prices, _ = appliances.enroll(appliances.source.appliances(), 0, 4)
    data = {}
    for name in ("lag0", "lag6", "lag12", "lag24", "lag48", "noise", "noise_only"):
        lag, stride, _, noise = TRIALS[name]
        trial = empty()
        for line, n in prices.items():
            cap = line[0] * 90 // 100
            for phase in range(stride):
                trial["reference"]["registered"] += n
                times = range(1 + phase, len(line), stride)
                add(trial, line, line[0], cap, times, lag, noise, n)
        data["appliance_" + name] = trial
    return data


def run(root, only=None):
    data = {name: empty() for name in TRIALS}
    for i, month in enumerate(source.MONTHS):
        if only and month != only:
            continue
        active = month_rows(root, month)
        weekday = date(2019 + i // 3, (i + 9) % 12 + 1, 11).weekday()
        for report in data.values():
            report["reference"]["registered"] += sum(active.values())
        free = [(weekday + (t - 1) // 4) % 7 == 6 for t in range(source.N + 1)]
        for (phase, (base, cap, prices, selected)), n in active.items():
            initial = source.amount(base, 0)
            fixed = tuple(source.amount(p, 0) for p in prices)
            weekly = tuple(
                p if day else f for p, day, f in zip(prices, free, fixed, strict=True)
            )
            for name, (lag, stride, group, noise) in TRIALS.items():
                line = (
                    weekly
                    if group == "all" or group == "selected" and selected
                    else fixed
                )
                times = range(1 + phase % stride, len(line), stride)
                add(data[name], line, initial, cap, times, lag, noise, n)
        print(month, data["lag6"]["reference"], flush=True)
    return data


def validate(data):
    groups = {k for k in TRIALS if k.startswith(("lag", "noise"))}
    require(set(data) == set(TRIALS) | {"appliance_" + k for k in groups})
    for key, panel in data.items():
        ref = Counter(panel["reference"])
        rows = panel["methods"]
        require(set(rows) == set(MODES) and set(panel["paired"]) == set(MODES[1:]))
        require(
            ref["registered"] == (1783 * 4 if key.startswith("appliance") else 103713)
        )
        require(ref["second"] <= ref["first"] <= ref["registered"])
        for stage in ("first", "second"):
            require(ref["reachable_both"] <= ref["seen_" + stage] <= ref[stage])
        for mode, row in rows.items():
            require(all(type(v) is int and v >= 0 for v in row.values()))
            require(ref["registered"] <= row["carts"] <= 4 * ref["registered"])
            require(
                max(row["additional"], row["unknown"])
                <= row["carts"] - ref["registered"]
            )
            require(
                row["both"]
                <= min(
                    row["first"],
                    row["second"],
                    ref["reachable_both"],
                    row["two_alerts"],
                )
            )
            require(
                row["first"] <= ref["seen_first"]
                and row["second"] <= ref["seen_second"]
            )
            require(
                row["exhausted"] >= row["two_alerts"]
                and row["alerts"] >= row["first"] + row["second"]
            )
            require(row["alerts"] <= ref["registered"] + row["two_alerts"])
            if mode != "auto":
                paired = panel["paired"][mode]
                require(all(type(v) is int and v >= 0 for v in paired.values()))
                for metric in ("first", "second", "both", "alerts"):
                    require(
                        rows["auto"][metric] + paired[metric + "_add"]
                        == row[metric] + paired[metric + "_loss"]
                    )
        require(rows["auto"]["additional"] == 0)
        for m in ("second", "catchup"):
            require(rows[m]["first"] == rows["auto"]["first"])
        if key.endswith("lag0"):
            require(rows["auto"]["both"] == ref["reachable_both"])
            require(
                all(
                    rows["auto"] == rows[m]
                    for m in ("side", "second", "catchup", "amount")
                )
            )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cosmetics", type=Path)
    cli.add_argument("--appliances", action="store_true")
    args = cli.parse_args()
    data = json.loads(OUT.read_bytes())
    validate(data)
    if args.cosmetics:
        require(run(args.cosmetics) == {k: data[k] for k in TRIALS})
    if args.appliances:
        require(
            online() == {k: v for k, v in data.items() if k.startswith("appliance_")}
        )
    print("both", *MODES)
    for label, panel in data.items():
        print(label, *(panel["methods"][k]["both"] for k in MODES))


if __name__ == "__main__":
    main()

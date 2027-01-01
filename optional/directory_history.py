"""Offline seller discovery from historical panels, with one paid directory read."""

import argparse
import csv
import hashlib
import io
import json
import random
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "artifacts/prices-grocery"
REPORT = ROOT / "results/directory-history.json"
DAILY = "beaf17901b2d6ce371d242701e780606bdae1700aeb9e96a859b02d599deb348"
ONLINE = "bcc89ace43e007b6c2efc5d9bbf0259449585060b85a4d1c7b2c92161ba7c272"
SEEDS = (421, 422, 423, 424)
CAPS = (1, 5, 10, 25)
SIGNALS = ("changed", "down")
BASELINES = ("rotation", "breadth", "history")
MODES = ("fill", "only", "late", "outage", "noise10", "noise50")
INITIAL = "d612f3c1d9c62b011626024475e3d0a0ee79b95e66b92976033c45a6f89fbd12"
TARGETS = (5, 10, 20)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def daily(month="2025-01", checksum=DAILY, days=31):
    """Read a previously pinned PriceCatcher month in calendar order."""
    path = SOURCES / f"pricecatcher_{month}.csv"
    if digest(path.read_bytes()) != checksum:
        raise ValueError("Unexpected PriceCatcher file")
    with path.open(encoding="utf-8-sig") as raw:
        rows = csv.reader(raw)
        if next(rows) != ["date", "premise_code", "item_code", "price"]:
            raise ValueError("Unexpected daily columns")
        row = next(rows, None)
        for day in range(1, days + 1):
            current = defaultdict(dict)
            while row and row[0] == f"{month}-{day:02}":
                _, seller, item, value = row
                inventory = current[int(seller)]
                price = round(float(value) * 100)
                if price <= 0 or int(item) in inventory:
                    raise ValueError("Ambiguous daily price")
                inventory[int(item)] = price
                row = next(rows, None)
            yield dict(current)
        if row is not None:
            raise ValueError("Unexpected daily ordering")


def appliances():
    with ZipFile(SOURCES / "market.zip") as archive:
        names = sorted(
            n for n in archive.namelist() if re.fullmatch(r"prices/[0-9]+\.csv", n)
        )
        tables = [archive.read(name) for name in names]
    if digest("\n".join(map(digest, tables)).encode()) != ONLINE:
        raise ValueError("Expected appliance price tables V2")
    start = datetime(2015, 7, 24, 1)  # noqa: DTZ001 - timezone absent in the source
    slots = [defaultdict(dict) for _ in range(324)]
    for item, table in enumerate(tables):
        rows = csv.reader(io.StringIO(table.decode()), delimiter=";")
        sellers = list(map(int, next(rows)[1:]))
        if len(set(sellers)) != 258:
            raise ValueError("Unexpected sellers")
        for i, (slot, row) in enumerate(zip(slots, rows, strict=True)):
            if row[0].strip() != (start + timedelta(hours=6 * i)).strftime(
                "%d/%m/%y %H:%M"
            ):
                raise ValueError("Unexpected time label")
            for seller, value in zip(sellers, row[1:], strict=True):
                if value.strip() not in ("", "NaN") and float(value) > 0:
                    slot[seller][item] = round(float(value) * 100)
    yield from map(dict, slots)


def hints(before, now):
    """Same two public seller sets for everyone. No access to registrations."""
    changed = {s for s in before.keys() | now.keys() if now.get(s) != before.get(s)}
    down = {
        s
        for s in changed & before.keys() & now.keys()
        if any(p < before[s].get(i, 0) for i, p in now[s].items())
    }
    return {"changed": changed, "down": down}


class Frame(NamedTuple):
    signals: dict
    crossings: Counter
    gaps: Counter
    listed: frozenset


def training(slots, split):
    previous = enrolled = {}
    pairs, drops = Counter(), Counter()
    seen = set()
    for t in range(split):
        current = next(slots)
        seen.update(current)
        if current:
            enrolled = current
            enrolled_at = t
        for seller in previous.keys() & current.keys():
            then, now = previous[seller], current[seller]
            overlap = then.keys() & now.keys()
            pairs[seller] += len(overlap)
            drops[seller] += sum(10 * now[k] <= 9 * then[k] for k in overlap)
        if t == split - 1:
            prior = hints(previous, current)
        previous = current
    if not enrolled:
        raise ValueError("No enrollment prices")
    pooled = sum(drops.values()) / max(1, sum(pairs.values()))
    score = {
        s: len(items) * (drops[s] + 100 * pooled) / (pairs[s] + 100)
        for s, items in enrolled.items()
    }
    return enrolled, enrolled_at, score, previous, prior, seen


def evaluate(slots, split):
    """Build independent first-crossing labels. Only hints reach the picker."""
    slots = iter(slots)
    enrolled, enrolled_at, score, previous, prior, seen = training(slots, split)
    breadth = {s: len(items) for s, items in enrolled.items()}
    pending = {s: dict(items) for s, items in enrolled.items()}
    unseen = {s: set(items) for s, items in enrolled.items()}
    frames = []
    directory_rows = 0
    for now in slots:
        seen.update(now)
        directory_rows += len(seen)
        events, gaps = Counter(), Counter()
        for s in enrolled.keys() & now.keys():
            unseen[s].difference_update(now[s])
            for i in pending[s].keys() & now[s].keys():
                if now[s][i] * 10 <= pending[s][i] * 9:
                    del pending[s][i]
                    if i in previous.get(s, {}):
                        events[s] += 1
                    else:
                        gaps[s] += 1
        frames.append(Frame(hints(previous, now), events, gaps, frozenset(seen)))
        previous = now
    n = len(enrolled)
    meta = {
        "train": split,
        "registration_slot_zero_based": enrolled_at,
        "sellers": n,
        "watches": sum(breadth.values()),
        "test": len(frames),
        "unseen": sum(map(len, unseen.values())),
        "all_sellers": len(seen),
        "directory_rows": directory_rows,
        "events": sum(f.crossings.total() for f in frames),
        "gaps": sum(f.gaps.total() for f in frames),
        "event_sellers": len(set().union(*(f.crossings for f in frames))),
        "all_reads": n * len(frames),
    }
    signals = {}
    for key in SIGNALS:
        signals[key] = {
            "published": sum(len(f.signals[key]) for f in frames),
            "reads_uncapped": len(frames)
            + sum(len(f.signals[key] & enrolled.keys()) for f in frames),
            "covered": sum(
                sum(count for s, count in f.crossings.items() if s in f.signals[key])
                for f in frames
            ),
            "gap_covered": sum(
                sum(count for s, count in f.gaps.items() if s in f.signals[key])
                for f in frames
            ),
            "peak_reads": 1
            + max(len(f.signals[key] & enrolled.keys()) for f in frames),
        }
    # All participants use the same published seller universe and watch group.
    budgets = {}
    for pct in CAPS:
        limit = max(1, n * pct // 100)
        trials = [
            trial(frames, prior, breadth, score, limit, j) for j in range(len(SEEDS))
        ]
        budgets[str(pct)] = {
            "limit": limit,
            "arms": {
                key: {
                    metric: [run[key][metric] for run in trials]
                    for metric in trials[0][key]
                }
                for key in trials[0]
            },
        }
    return {"population": meta, "signals": signals, "budgets": budgets}


def order(cycle, at, breadth, score):
    rotated = cycle[at:] + cycle[:at]
    return {
        "rotation": rotated,
        "breadth": sorted(rotated, key=lambda s: -breadth[s]),
        "history": sorted(rotated, key=lambda s: -score[s]),
    }


def prioritize(ranked, highlighted, limit, fill):
    """Charge one request even if the directory was unreachable."""
    remaining = limit - 1
    marked = [s for s in ranked if s in highlighted]
    if fill and len(marked) < remaining:
        marked.extend(s for s in ranked if s not in highlighted)
    return set(marked[:remaining])


def pick(rank, current, previous, noise, offline, limit):
    choices = {name: set(row[:limit]) for name, row in rank.items()}
    for key in SIGNALS:
        for mode in MODES:
            highlighted = current[key]
            if mode == "late":
                highlighted = previous[key]
            elif mode == "outage" and offline:
                highlighted = set()
            elif mode in noise:
                highlighted = highlighted | noise[mode]
            choices[key + "." + mode] = prioritize(
                rank["history"], highlighted, limit, mode != "only"
            )
    return choices


def trial(frames, prior, breadth, score, limit, j):
    seed = SEEDS[j]
    cycle = sorted(breadth)
    random.Random(seed).shuffle(cycle)
    noise_rng = random.Random(10_000 + seed)
    totals = defaultdict(Counter)
    found = defaultdict(set)
    for t, frame in enumerate(frames):
        rank = order(cycle, t * limit % len(cycle), breadth, score)
        # Synthetic revisions are shared between the two signals and independent of prices.
        draws = {s: noise_rng.random() for s in sorted(frame.listed)}
        noise = {
            f"noise{p}": {s for s, u in draws.items() if u < p / 100} for p in (10, 50)
        }
        picks = pick(rank, frame.signals, prior, noise, t % 4 == j, limit)
        prior = frame.signals
        baseline = picks["history"]
        for name, selected in picks.items():
            hits = selected & frame.crossings.keys()
            found[name].update(hits)
            if name not in BASELINES:
                key, mode = name.split(".")
                totals[name]["published"] += len(
                    frame.signals[key] | noise.get(mode, set())
                )
            totals[name].update(
                hits=sum(frame.crossings[s] for s in hits),
                gaps=sum(frame.gaps[s] for s in selected & frame.gaps.keys()),
                gained=sum(frame.crossings[s] for s in hits - baseline),
                lost=sum(
                    frame.crossings[s]
                    for s in (baseline - selected) & frame.crossings.keys()
                ),
                reads=len(selected) + (name not in BASELINES),
            )
    for name, counts in totals.items():
        counts["event_sellers"] = len(found[name])
    return totals


class ActiveReader:
    """Reweight a fixed prior with completions seen by this reader alone."""

    def __init__(self, enrolled, score):
        self.rate = {s: score[s] / len(items) for s, items in enrolled.items()}
        self.pending = {s: set(items) for s, items in enrolled.items()}

    def select(self, cycle, cap, down=None, large=None):
        cost = int(down is not None)
        ranking = sorted(
            cycle,
            key=lambda s: (
                -int(bool(large) and s in large),
                -int(bool(down) and s in down),
                -self.rate[s] * len(self.pending[s]),
            ),
        )
        return set(ranking[: cap - cost])

    def observe(self, selected, qualifies):
        for seller in selected:
            self.pending[seller].difference_update(qualifies.get(seller, ()))


def explore(slots, split):
    """Post-hoc private targets and one extra public flag per down update."""
    slots = iter(slots)
    enrolled, _, score, previous, _, _ = training(slots, split)
    n = len(enrolled)
    limit = max(1, n // 10)
    cycles = []
    for seed in SEEDS:
        cycle = sorted(enrolled)
        random.Random(seed).shuffle(cycle)
        cycles.append(cycle)
    arms = ("direct", "down", "large")
    readers = {
        (target, j, arm): ActiveReader(enrolled, score)
        for target in TARGETS
        for j in range(len(SEEDS))
        for arm in arms
    }
    truth = {
        target: {s: set(items) for s, items in enrolled.items()} for target in TARGETS
    }
    counts = {str(target): Counter() for target in TARGETS}
    totals = defaultdict(Counter)
    high_writes = 0
    for t, now in enumerate(slots):
        down = hints(previous, now)["down"]
        large = {
            s
            for s in down
            if any(10 * p <= 9 * previous[s].get(i, 0) for i, p in now[s].items())
        }
        high_writes += len(large)
        for target in TARGETS:
            qualifies = {}
            events, gaps = Counter(), Counter()
            for s in enrolled.keys() & now.keys():
                matches = {
                    i
                    for i in now[s].keys() & enrolled[s].keys()
                    if 100 * now[s][i] <= (100 - target) * enrolled[s][i]
                }
                if not matches:
                    continue
                qualifies[s] = matches
                first = matches & truth[target][s]
                truth[target][s].difference_update(first)
                known = first & previous.get(s, {}).keys()
                events[s] = len(known)
                gaps[s] = len(first) - len(known)
            counts[str(target)].update(
                events=events.total(),
                gaps=gaps.total(),
                large_events=sum(events[s] for s in events.keys() & large),
            )
            for j, cycle in enumerate(cycles):
                start = t * limit % n
                rotated = cycle[start:] + cycle[:start]
                for arm in arms:
                    reader = readers[target, j, arm]
                    selected = reader.select(
                        rotated,
                        limit,
                        down if arm != "direct" else None,
                        large if arm == "large" else None,
                    )
                    reader.observe(selected, qualifies)
                    if arm == "direct":
                        base = selected
                    totals[target, j, arm].update(
                        hits=sum(events[s] for s in selected),
                        gaps=sum(gaps[s] for s in selected),
                        gained=sum(events[s] for s in selected - base),
                        lost=sum(events[s] for s in base - selected),
                        reads=len(selected) + (arm != "direct"),
                    )
        previous = now
    return {
        "large_updates": high_writes,
        "targets": {
            str(target): dict(counts[str(target)])
            | {
                "arms": {
                    arm: {
                        k: [totals[target, j, arm][k] for j in range(len(SEEDS))]
                        for k in totals[target, 0, arm]
                    }
                    for arm in arms
                }
            }
            for target in TARGETS
        },
    }


def verify_panel(panel):
    meta, signals, budgets = panel["population"], panel["signals"], panel["budgets"]
    n, ticks = meta["sellers"], meta["test"]
    events, gaps = meta["events"], meta["gaps"]
    if not (
        meta["all_reads"] == n * ticks
        and 0 < n <= meta["all_sellers"]
        and meta["event_sellers"] <= min(n, events)
        and 0 <= events + gaps <= meta["watches"] - meta["unseen"] <= meta["watches"]
        and n * ticks <= meta["directory_rows"] <= ticks * meta["all_sellers"]
    ):
        raise ValueError("Inconsistent enrollment")
    if set(signals) != set(SIGNALS) or set(budgets) != set(map(str, CAPS)):
        raise ValueError("Missing signal or budget")
    for key, counts in signals.items():
        if not (
            counts["covered"] == events
            and 0 <= counts["gap_covered"] <= gaps
            and (key != "changed" or counts["gap_covered"] == gaps)
            and 1 <= counts["peak_reads"] <= n + 1
            and ticks <= counts["reads_uncapped"] <= ticks * counts["peak_reads"]
            and counts["reads_uncapped"] - ticks
            <= counts["published"]
            <= meta["directory_rows"]
        ):
            raise ValueError("Unreconciled public updates")
    names = set(BASELINES) | {s + "." + m for s in SIGNALS for m in MODES}
    for pct, budget in budgets.items():
        cap, arms = budget["limit"], budget["arms"]
        if set(arms) != names or cap != max(1, n * int(pct) // 100):
            raise ValueError("Invalid budget")
        for name, row in arms.items():
            fields = {"event_sellers", "hits", "gained", "lost", "gaps", "reads"}
            if name not in BASELINES:
                fields.add("published")
            if set(row) != fields or any(
                len(a) != len(SEEDS) or any(type(x) is not int or x < 0 for x in a)
                for a in row.values()
            ):
                raise ValueError("Invalid replicate counts")
            for j in range(len(SEEDS)):
                hit, base = row["hits"][j], arms["history"]["hits"][j]
                gained, lost = row["gained"][j], row["lost"][j]
                if not (
                    hit == base + gained - lost
                    and gained <= hit
                    and lost <= base
                    and hit + lost <= events
                    and (name != "history" or not gained and not lost)
                    and row["event_sellers"][j] <= min(hit, meta["event_sellers"])
                    and row["gaps"][j] <= gaps
                    and ticks <= row["reads"][j] <= cap * ticks
                    and (name.endswith(".only") or row["reads"][j] == cap * ticks)
                    and (cap > 1 or name in BASELINES or not hit and not row["gaps"][j])
                ):
                    raise ValueError("Inconsistent paired counts or request total")
                if name in BASELINES:
                    continue
                key, mode = name.split(".")
                signal = signals[key]
                if not (
                    signal["published"] <= row["published"][j] <= meta["directory_rows"]
                    and (
                        mode.startswith("noise")
                        or row["published"][j] == signal["published"]
                    )
                ):
                    raise ValueError("Invalid publication costs")
                if mode == "only" and not (
                    row["reads"][j] <= signal["reads_uncapped"]
                    and row["gaps"][j] <= signal["gap_covered"]
                    and hit == arms[key + ".fill"]["hits"][j]
                    and (cap < signal["peak_reads"] or hit == events)
                ):
                    raise ValueError("Inconsistent sparse policy")


def encode(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def validate(data):
    original = {name: data[name] for name in ("daily", "appliances")}
    if digest(encode(original)) != INITIAL:
        raise ValueError("Preplanned results changed")
    for name, checksum, train, test in (
        ("daily", DAILY, 14, 17),
        ("appliances", ONLINE, 216, 108),
    ):
        panel = data[name]
        if (
            panel["sha256"] != checksum
            or panel["population"]["test"] != test
            or panel["population"]["train"] != train
        ):
            raise ValueError("Unexpected source panel")
        verify_panel(panel)
        additional = data["exploratory"][name]
        if (
            not 0
            <= additional["large_updates"]
            <= panel["signals"]["down"]["published"]
        ):
            raise ValueError("Unexpected additional flags")
        for target in TARGETS:
            row = additional["targets"][str(target)]
            if target == 10 and any(
                row[k] != panel["population"][k] for k in ("events", "gaps")
            ):
                raise ValueError("First crossing labels changed")
            if not 0 <= row["large_events"] <= row["events"]:
                raise ValueError("Unreconciled events")
            for j, base in enumerate(row["arms"]["direct"]["hits"]):
                for arm in ("direct", "down", "large"):
                    counts = row["arms"][arm]
                    if not (
                        counts["reads"][j] == panel["budgets"]["10"]["limit"] * test
                        and counts["hits"][j]
                        == base + counts["gained"][j] - counts["lost"][j]
                        and 0
                        <= counts["gained"][j]
                        <= counts["hits"][j]
                        <= row["events"] - counts["lost"][j]
                        and 0 <= counts["lost"][j] <= base
                        and 0 <= counts["gaps"][j] <= row["gaps"]
                    ):
                        raise ValueError("Inconsistent exploratory counts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--save", action="store_true")
    action.add_argument("--check", action="store_true")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.replay:
        data = {
            "daily": evaluate(daily(), 14) | {"sha256": DAILY},
            "appliances": evaluate(appliances(), 216) | {"sha256": ONLINE},
            "exploratory": {
                "daily": explore(daily(), 14),
                "appliances": explore(appliances(), 216),
            },
        }
        validate(data)
        raw = encode(data)
        if args.save:
            REPORT.write_bytes(raw)
        elif REPORT.read_bytes() != raw:
            raise SystemExit("Replay changed")
    elif args.save:
        parser.error("Pass --replay to read source archives")
    else:
        data = json.loads(REPORT.read_bytes())
        validate(data)
    for name in ("daily", "appliances"):
        panel = data[name]
        print(name, panel["population"], panel["signals"])


if __name__ == "__main__":
    main()

"""One public event stream per host and shop, including incidental and idle traffic."""

import argparse
import json
import random
from functools import lru_cache
from pathlib import Path

from . import directory_history as lab
from .directory_transfer import PIN

RESULT = Path(__file__).resolve().parents[1] / "results/relay-cost.json"
SEED = 2929
SHAPES = ("one", "same", "spread")
METHODS = (
    "individual",
    "store",
    "combined",
    "quote",
    "lookup",
    "prices",
    "check4",
    "resume4",
    "silent",
    "rescue4",
    "adjacent",
    "peak",
)
STREAM = METHODS[3:]
CHECKS = ("check4", "resume4", "rescue4")
HEADER = 192
QUOTE = 512
KEEP = 15
MICRO = 3  # comment line and event boundary, no transport frames


def encode(obj):
    return json.dumps(obj, separators=(",", ":")).encode()


def event_size(index, updates, prices):
    if not updates:
        return 0
    payload = updates if prices else [item for item, _ in updates]
    return len(f"id:{index}\ndata:".encode() + encode(payload) + b"\n\n")


def assign(initial):
    rng = random.Random(SEED)
    eligible = sorted(s for s, row in initial.items() if len(row) >= 8)
    rng.shuffle(eligible)
    shops = eligible[: len(eligible) // 8 * 8]
    return {s: tuple(rng.sample(sorted(initial[s]), 8)) for s in shops}


def portfolios(selected, shape):
    shops = list(selected)
    if shape == "one":
        return [[(s, i)] for s, items in selected.items() for i in items]
    if shape == "same":
        return [[(s, i) for i in items] for s, items in selected.items()]
    if shape == "spread":
        return [
            [(s, selected[s][j]) for s in shops[start : start + 8]]
            for start in range(0, len(shops), 8)
            for j in range(8)
        ]
    raise ValueError("Unknown allocation")


def filtered(updates, previous):
    return [(i, p) for i, p in updates if crossed(p, previous.get(i, 0))]


def history(tables, selected):
    frames = []
    highest = {s: {} for s in selected}
    for t, table in enumerate(tables):
        state = {}
        feed = {}
        for s, items in selected.items():
            latest = table.get(s, {})
            for item in items:
                state[s, item] = latest.get(item, 0)
            if t:
                old = tables[t - 1].get(s, {})
                updates = [
                    (i, latest.get(i, 0))
                    for i in sorted(old.keys() | latest.keys())
                    if old.get(i, 0) != latest.get(i, 0)
                ]
                peak = filtered(updates, highest[s])
                adjacent = filtered(updates, old)
                feed[s] = (
                    event_size(t, updates, False),
                    event_size(t, updates, True),
                    len(updates),
                    {
                        k: (event_size(t, v, True), frozenset(i for i, _ in v))
                        for k, v in [("adjacent", adjacent), ("peak", peak)]
                    },
                )
            for i, p in latest.items():
                highest[s][i] = max(p, highest[s].get(i, 0))
        frames.append((state, feed))
    return frames


def crossed(current, original):
    return current > 0 and 10 * current <= 9 * original


def labels(frames):
    initial = frames[0][0]
    first = {}
    for t, (state, _) in enumerate(frames[1:], 1):
        for pair, price in state.items():
            if pair not in first and crossed(price, initial[pair]):
                first[pair] = t
    return first


@lru_cache(maxsize=8192)
def row_bytes(pair, price):
    return len(encode([*pair, price]))


def public(stats, pairs, state, mode, previous=None):
    if not pairs:
        return
    # A strong aggregate reader pays no body cost if all its watched items stayed put.
    if mode == "individual":
        stats["public"] += len(pairs)
        for pair in pairs:
            if previous is None or state[pair] != previous[pair]:
                stats["reply"] += 2 + row_bytes(pair, state[pair])
        return
    if mode == "combined":
        stats["public"] += 1
        if previous is None or any(state[x] != previous[x] for x in pairs):
            stats["reply"] += 1 + sum(1 + row_bytes(p, state[p]) for p in pairs)
        return
    groups = {}
    for p in pairs:
        groups.setdefault(p[0], []).append(p)
    for group in groups.values():
        public(stats, group, state, "combined", previous)


def omitted(t, shop):
    # Exogenous systematic outage with a different phase for each shop.
    return (t + shop) % 5 == 0


def replay(frames, first, groups, mode):
    if mode not in METHODS:
        raise ValueError("Unknown transport")
    initial = frames[0][0]
    stats = dict.fromkeys(
        (
            "public",
            "streams",
            "periods",
            "reply",
            "events",
            "rows",
            "event_bytes",
            "quotes",
            "timely",
            "later",
            "missed",
        ),
        0,
    )
    stream = mode in STREAM
    for group in groups:
        active = set(group)
        public(stats, active, initial, mode)
        if stream:
            stats["streams"] += len({p[0] for p in active})
        for t, (state, feed) in enumerate(frames[1:], 1):
            if not active:
                break
            previous = frames[t - 1][0]
            if not stream:
                public(stats, active, state, mode, previous)
                inspected = active
            else:
                recovering = mode in CHECKS and t % 4 == 0
                shops = {p[0] for p in active}
                stats["periods"] += len(shops)
                if mode == "resume4" and recovering:
                    stats["streams"] += len(shops)
                if mode in ("silent", "rescue4"):
                    shops = {s for s in shops if not omitted(t, s)}
                for s in shops:
                    ids, priced, rows, subset = feed[s]
                    if mode in subset:
                        priced, changed = subset[mode]
                        rows = len(changed)
                    stats["events"] += int(bool(rows))
                    stats["event_bytes"] += (
                        ids if mode in ("quote", "lookup") else priced
                    )
                    stats["rows"] += rows
                if recovering:
                    public(stats, active, state, "store")
                    inspected = active
                else:
                    inspected = {
                        p
                        for p in active
                        if p[0] in shops
                        and state[p] != previous[p]
                        and (
                            mode not in ("adjacent", "peak")
                            or p[1] in feed[p[0]][3][mode][1]
                        )
                    }
                if mode == "lookup":
                    public(stats, inspected, state, "individual")
            found = [p for p in inspected if crossed(state[p], initial[p])]
            stats["quotes"] += len(inspected) if mode == "quote" else len(found)
            stats["timely"] += sum(first[p] == t for p in found)
            stats["later"] += sum(first[p] < t for p in found)
            active.difference_update(found)
        stats["missed"] += sum(p in first for p in active)
    return stats


def cost(row, seconds, buyers=1, registration=0, header=HEADER, quote=QUOTE):
    individual = buyers * (row["quotes"] + registration)
    requests = row["public"] + row["streams"] + individual
    idle = row["periods"] * seconds
    total = row["reply"] + row["event_bytes"] + requests * header + individual * quote
    return (requests, total, total + idle // KEEP * MICRO)


def break_even(base, feed, seconds):
    surplus = cost(base, seconds)[1] - cost(feed, seconds)[1]
    return (
        (MICRO * feed["periods"] * seconds + surplus - 1) // surplus
        if surplus > 0
        else None
    )


def compare(frames, selected, seconds):
    first = labels(frames)
    result = {}
    for shape in SHAPES:
        groups = portfolios(selected, shape)
        methods = {}
        for method in METHODS:
            row = replay(frames, first, groups, method)
            methods[method] = row
        result[shape] = {
            "hosts": len(groups),
            "methods": methods,
            "seconds_to_parity": break_even(
                methods["store"], methods["prices"], seconds
            ),
        }
    return {
        "sellers": len(selected),
        "pairs": len(selected) * 8,
        "eligible": len(first),
        "steps": len(frames) - 1,
        "seconds": seconds,
        "comparisons": result,
    }


def panel(iterator, split, seconds):
    iterator = iter(iterator)
    for _ in range(split):
        enrollment = next(iterator)
    selected = assign(enrollment)
    tables = [enrollment, *iterator]
    frames = history(tables, selected)
    return compare(frames, selected, seconds)


def measure():
    all_data = {"sources": {"appliances": lab.ONLINE, **PIN}, "seed": SEED}
    all_data["appliances"] = panel(lab.appliances(), 216, 21600)
    for month, digest in PIN.items():
        all_data[month] = panel(lab.daily(month, digest), 14, 86400)
    return all_data


def pack(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def audit(data):
    if data["sources"] != {"appliances": lab.ONLINE, **PIN} or data["seed"] != SEED:
        raise ValueError("Input metadata changed")
    for key in data["sources"]:
        d = data[key]
        if (
            d["pairs"] != d["sellers"] * 8
            or d["sellers"] % 8
            or d["pairs"] < 64
            or not 0 < d["eligible"] <= d["pairs"]
        ):
            raise ValueError("Invalid cohort")
        for shape in SHAPES:
            summary = d["comparisons"][shape]
            m = summary["methods"]
            if summary["hosts"] != d["pairs"] // (1 if shape == "one" else 8):
                raise ValueError("Watch assignment")
            if summary["seconds_to_parity"] != break_even(
                m["store"], m["prices"], d["seconds"]
            ):
                raise ValueError("Wrong break-even")
            if not (
                m["peak"]["event_bytes"] <= m["prices"]["event_bytes"]
                and cost(m["peak"], d["seconds"])[0]
                == cost(m["prices"], d["seconds"])[0]
            ):
                raise ValueError("Changed work for price filtering")
            for method in METHODS:
                row = m[method]
                if (
                    any(type(x) is not int or x < 0 for x in row.values())
                    or row["timely"] + row["later"] + row["missed"] != d["eligible"]
                ):
                    raise ValueError("Bad cohort totals")
                if (
                    method not in ("silent", "rescue4", "adjacent")
                    and row["timely"] != d["eligible"]
                ):
                    raise ValueError("Unexplained miss")
                if row["quotes"] < row["timely"] + row["later"] or bool(
                    row["streams"]
                ) != (method in STREAM):
                    raise ValueError("Wrong request class")
    return data


def table(data):
    """Human-readable cost and sensitivity checks from the same recorded traces."""
    for key in data["sources"]:
        panel = data[key]
        step = panel["seconds"]
        for shape, block in panel["comparisons"].items():
            m = block["methods"]
            print(key, shape, "buyers=1", "hosts", block["hosts"])
            print("method requests no_ping_bytes with_ping_bytes timely late missed")
            for name, row in m.items():
                print(
                    name, *cost(row, step), row["timely"], row["later"], row["missed"]
                )
            print(
                "period to parity in seconds", break_even(m["store"], m["peak"], step)
            )
            if shape != "same":
                continue
            for buyers in (1, 8):
                for cold in (0, panel["pairs"]):
                    keys = ("store", "quote", "lookup", "peak")
                    counts = [cost(m[k], step, buyers, cold)[0] for k in keys]
                    print("buyers", buyers, "initial_quote", bool(cold), *keys, *counts)
            for header in (64, 192, 512):
                for quote in (512, 2048):
                    values = [
                        cost(m[k], step, header=header, quote=quote)[1]
                        for k in ("store", "peak")
                    ]
                    print(
                        "overhead",
                        header,
                        "quote_bytes",
                        quote,
                        "before_pings",
                        *values,
                    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--replay", action="store_true")
    action.add_argument("--check", action="store_true")
    action.add_argument("--save", action="store_true")
    cli.add_argument("--table", action="store_true")
    args = cli.parse_args()
    data = audit(json.loads(RESULT.read_bytes()) if args.check else measure())
    if args.save:
        with RESULT.open("xb") as f:
            f.write(pack(data))
    elif pack(data) != RESULT.read_bytes():
        raise ValueError("Stored values differ")
    if args.table:
        table(data)
    print("Validated three panels with twelve methods and three host allocations each.")

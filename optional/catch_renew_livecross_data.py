"""Offline replay of budget crossings and active episodes at read boundaries."""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from itertools import groupby
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple

from tools import offerwatch_renew_livecross_window as packet

from . import catch_renew_changepass_data as data
from . import catch_renew_freshgroup_data as retail
from . import catch_renew_queueonce_data as gas
from . import catch_renew_readycast_data as spot

ROOT = data.ROOT
OUT = ROOT / "results/measured/catch-renew-livecross-data.json"
PLAN = ROOT / "research/catch-renew-livecross-data-plan.ko.md"
PIN = "7fbaa5a570c124dbde4874cb8d1870aa8a2284731377357b14673386d1573cf3"
DIGITAL = ("steam", "wool")
AWS = ("2024-09", "2025-11")
FUELS = ("Unleaded", "Diesel")
FEEDS = (*DIGITAL, *AWS, "fuel")
RATIOS = (99, 100)
DAY = 86400
METHODS = (
    "adjacent",
    "endpoints",
    "tail64",
    "tail8",
    "own",
    "either",
    "pastPeers",
    "futurePeers",
    "ever",
    "price",
)
LIMITS = ("retained", "retained1", "refreshed", "refreshed1")
ELIGIBILITY = ("Hit", "Endpoint", "Adjacent", "Tail", "False")
FIELDS = (
    "items",
    "events",
    "reads",
    "missing",
    "recoveries",
    "possibleExtra",
    "visible",
    "repeat",
    "same",
    "inBudget",
    "unproven",
    "duplicates",
    "duplicateItems",
    "itemsWithEvents",
    "itemsVisible",
    "falseEndpoint",
    "multi",
    "multiEndpoint",
    "multiOwn",
    "oversize",
    "samePriceRepeat",
    "afterUnknown",
    "startsInside",
    "returned",
    "latestLower",
    *(a + b for a in LIMITS for b in ELIGIBILITY),
    *METHODS,
)


def check(ok):
    if not ok:
        raise ValueError("inconsistent budget-entry evidence")


def paces(name):
    return (
        (1, 4, 16)
        if name in DIGITAL
        else (3, 60, 3600, 21600, DAY)
        if name in AWS
        else (3600, 43200, DAY, 7 * DAY, 28 * DAY)
    )


class Item(NamedTuple):
    order: str
    activity: int
    prices: list


class Board(NamedTuple):
    tick: dict
    order: dict
    sizes: dict


class Timeline(NamedTuple):
    duration: int
    origin: int
    stamps: tuple = ()

    def at(self, index):
        return self.stamps[index] if self.stamps else self.origin + 1000 * index


def bounds(reference, head, now, n, prior_read):
    """Time and row filters only. The device must also validate bytes and provenance."""
    result = []
    renewed = n + (head < now)
    for delay, name in ((0, "retained"), (1000, "retained1")):
        if (
            n < packet.MAX_ROWS
            and now + delay - reference <= packet.MAX_AGE
            and now + delay - head < 3000
        ):
            result.append(name)
    for delay, name in ((0, "refreshed"), (1000, "refreshed1")):
        if renewed < packet.MAX_ROWS and now + delay - prior_read <= packet.MAX_AGE:
            result.append(name)
    return tuple(result)


def eligibility(board, clock, step, items, examples, stats):
    """Fresh-quote sensitivity without assuming stale prices can be retimestamped."""
    previous = 0
    flags = {}
    extra = clock.duration // step
    for slot, last in board.tick.items():
        target = (slot + 1) * step
        start = slot * step
        n = board.sizes[slot]
        names = bounds(
            clock.at(previous), clock.at(last), clock.at(target), n, clock.at(start)
        )
        flags[slot] = names
        extra -= last == target
        for name in names:
            stats[name] += 1
            if name.endswith("1"):
                continue
            revised = name == "refreshed"
            length = n + (revised and last < target)
            if name not in examples or examples[name][0] < length:
                examples[name] = (
                    length,
                    items,
                    start if revised else previous,
                    last,
                    target,
                    revised,
                )
        previous = last
    stats["extraFrames"] += extra
    stats["scheduled"] += clock.duration // step
    return flags


def demonstrate(example, clock):
    size, block, first, last, target, revised = example
    times = sorted(
        {first, *(t for item in block for t, _ in item.prices if first < t <= last)}
    )
    if revised and last != target:
        times.append(target)
    check(len(times) == size + 1)
    now = clock.at(target)
    m = {
        "shop": "public",
        "zone": "price",
        "block": "g1",
        "codes": [f"p{j:02d}" for j in range(len(block))],
        "until": now + 6000,
    }
    rows = []
    for rev, t in enumerate(times, 1):
        values = [
            r.prices[bisect_right(r.prices, t, key=lambda x: x[0]) - 1][1]
            for r in block
        ]
        rows.append([rev, clock.at(t), values])
    packed = packet.seal(m, rows, now=now)
    check(packet.restore(m, rows[0], packed, now=now) == rows[1:])
    return {"bytes": len(packed), "rows": len(rows), "columns": len(block)}


def transitions(rows):
    result = []
    previous = -1
    for at, value in rows:
        check(
            type(at) is int
            and at > previous
            and (value is None or type(value) is int and value > 0)
        )
        previous = at
        if not result or result[-1][1] != value:
            result.append((at, value))
    check(result and result[0][0] == 0 and result[0][1])
    return result


def build_board(items, step):
    """Count actual changed public revisions, consolidating equal timestamps."""
    times = sorted({at for item in items for at, _ in item.prices[1:]})
    ticks = {}
    sizes = Counter()
    for at in times:
        slot = (at - 1) // step
        ticks[slot] = at
        sizes[slot] += 1
    return Board(ticks, {slot: i for i, slot in enumerate(ticks)}, dict(sizes))


def peers(items, step, prior):
    rank = sorted(items, key=lambda x: -(x.activity if prior else len(x.prices) - 1))
    return (
        {x.order for x in rank[:63]},
        build_board(rank[:63], step).tick,
        build_board(rank[:64], step).tick,
    )


def select(peer, order):
    top, first, extra = peer
    return extra if order in top else first


def summary(previous, amounts):
    """Largest amount since last unknown. No entry time can be inferred in general."""
    maximum = previous or 0
    for value in amounts:
        if value is None:
            maximum = 0
        elif value > maximum:
            maximum = value
    return maximum


def watch(rows, cap, step, board, smaller, past, future, flags=None):
    """Replay a fixed item without scanning periods containing only peer edits."""
    scores = Counter()
    paid = set()
    prices = rows[0][1]
    initial = prices <= cap
    unsupported = False
    previous_index = -1
    active_reads = unsupported_reads = seen = 0
    scores["startsInside"] = int(initial)
    for slot, events in groupby(rows[1:], key=lambda pair: (pair[0] - 1) // step):
        index = board.order[slot]
        if prices and prices <= cap:
            idle = index - previous_index - 1
            active_reads += idle
            if unsupported:
                unsupported_reads += idle
        previous_index = index
        anchor = prices
        entered = 0
        changes = []
        for at, value in events:
            prior = prices
            changes.append(value)
            if value is None or value > cap:
                scores["missing"] += value is None
                entered = 0
                unsupported = False
            elif prior is None or prior > cap:
                unsupported = prior is None
                entered = 2 if unsupported else 1
                scores["recoveries" if unsupported else "events"] += 1
            prices = value
        low = bool(prices and prices <= cap)
        independent = low and summary(anchor, changes) > cap
        check(independent == (entered == 1))
        if not low:
            continue
        active_reads += 1
        unsupported_reads += unsupported
        boundary = anchor is not None and anchor > cap
        if flags:
            for name in flags[slot]:
                if entered == 1:
                    scores[name + "Hit"] += 1
                    scores[name + "Endpoint"] += boundary
                    extra = (
                        name.startswith("refreshed")
                        and board.tick[slot] < (slot + 1) * step
                    )
                    scores[name + "Adjacent"] += not extra and board.sizes[slot] == 1
                    scores[name + "Tail"] += (
                        not extra
                        and prior is not None
                        and prior > cap
                        and board.tick[slot] == at
                    )
                elif boundary:
                    scores[name + "False"] += 1
        if entered != 1:
            scores["falseEndpoint"] += boundary
            scores["possibleExtra"] += entered == 2
            continue
        tail = prior is not None and prior > cap
        final = tail and board.tick[slot] == at
        size = board.sizes[slot]
        scores["adjacent"] += size == 1
        scores["endpoints"] += boundary
        scores["tail64"] += final
        scores["tail8"] += tail and smaller[slot] == at
        scores["own"] += tail
        scores["either"] += boundary or final
        scores["pastPeers"] += tail and past.get(slot, 0) <= at
        scores["futurePeers"] += tail and future.get(slot, 0) <= at
        scores["ever"] += not seen
        scores["price"] += prices not in paid
        scores["samePriceRepeat"] += prices in paid
        scores["same"] += anchor == prices
        scores["returned"] += bool(anchor and anchor <= cap)
        scores["afterUnknown"] += anchor is None
        scores["multi"] += size > 1
        scores["multiEndpoint"] += size > 1 and boundary
        scores["multiOwn"] += size > 1 and tail
        scores["oversize"] += size > 128
        scores["latestLower"] += not tail and prices < prior
        seen += 1
        paid.add(prices)
    if prices and prices <= cap:
        idle = len(board.tick) - previous_index - 1
        active_reads += idle
        if unsupported:
            unsupported_reads += idle
    duplicates = active_reads - unsupported_reads - seen
    scores.update(
        items=1,
        reads=len(board.tick),
        visible=seen,
        repeat=max(0, seen - 1),
        inBudget=active_reads,
        unproven=unsupported_reads,
        duplicates=duplicates,
        duplicateItems=int(duplicates > 0),
        itemsWithEvents=int(scores["events"] > 0),
        itemsVisible=int(seen > 0),
    )
    for name in METHODS:
        scores[name + "MissAny"] = int(scores[name] < seen)
        scores[name + "MissAll"] = int(seen > 0 and not scores[name])
    return scores


def empty():
    return Counter(
        dict.fromkeys(
            (*FIELDS, *(name + s for name in METHODS for s in ("MissAny", "MissAll"))),
            0,
        )
    )


def join(items, step, clock):
    examples = {}
    prior = peers(items, step, True)
    after = peers(items, step, False)
    stats = Counter(groups=0, reads=0, frames=0, multi=0, over128=0, last=0)
    stats.update(dict.fromkeys(LIMITS, 0))
    out = {str(r): empty() for r in RATIOS}
    for i in range(0, len(items), 64):
        block = items[i : i + 64]
        board = build_board(block, step)
        stats.update(
            groups=1,
            reads=len(board.tick),
            frames=sum(board.sizes.values()),
            multi=sum(n > 1 for n in board.sizes.values()),
            over128=sum(n > 128 for n in board.sizes.values()),
        )
        stats["last"] = len(block)
        flags = eligibility(board, clock, step, block, examples, stats)
        for j in range(0, len(block), 8):
            group = block[j : j + 8]
            narrow = build_board(group, step)
            for item in group:
                for ratio in RATIOS:
                    cap = max(1, item.prices[0][1] * ratio // 100)
                    counters = watch(
                        item.prices,
                        cap,
                        step,
                        board,
                        narrow.tick,
                        select(prior, item.order),
                        select(after, item.order),
                        flags,
                    )
                    out[str(ratio)].update(counters)
    return {
        "audit": stats,
        "examples": {k: demonstrate(v, clock) for k, v in examples.items()},
        **out,
    }


def replay(name, items, clock):
    check(len(items) >= 64)
    items.sort()
    check(len({r.order for r in items}) == len(items))
    return {
        "items": len(items),
        "changes": sum(len(r.prices) - 1 for r in items),
        "intervals": {str(p): join(items, p, clock) for p in paces(name)},
    }


def prepare(name, key, seq, begin, end):
    """No future observation enters the order, enrollment, price or training score."""
    i = bisect_right(seq, begin, key=lambda r: r[0])
    if not i or not seq[i - 1][1]:
        return None
    past = sum(seq[j - 1][1] != seq[j][1] for j in range(1, i))
    rows = [(0, seq[i - 1][1])]
    rows.extend((t - begin, v) for t, v in seq[i:] if t < end)
    return Item(data.digest(f"cross/{name}/{key}".encode()), past, transitions(rows))


def panels(folder, name, audit):
    wool = name == "wool"
    mark = 6 if wool else 18
    reader = data.wool_panel if wool else data.digital_panel
    series = []
    stamps = []
    for i, meta in enumerate(data.entries(name)):
        table, _, at = reader(folder, meta, audit)
        stamps.append(at)
        series.append({k: retail.amount(v, wool) for k, v in table.items()})
    audit["panels"] = len(series)
    check(len(series) - mark == (16 if wool else 48))
    items = []
    for key, value in series[mark - 1].items():
        if value:
            seq = [(i, r.get(key)) for i, r in enumerate(series)]
            item = prepare(name, key, seq, mark - 1, len(series))
            check(item is not None)
            items.append(item)
    clock = Timeline(len(series) - mark, stamps[mark - 1], tuple(stamps[mark - 1 :]))
    return {name: replay(name, items, clock)}


def monthly(folder, name):
    records, audit = spot.open_prices(folder, name)
    items = []
    for key, seq in records.items():
        item = prepare(name, key, seq, 2 * DAY, 30 * DAY)
        check(item is not None)
        items.append(item)
    origin = (date.fromisoformat(name + "-03") - date(1970, 1, 1)).days * DAY * 1000
    return {
        "audit": audit,
        "groups": {name: replay(name, items, Timeline(28 * DAY, origin))},
    }


def stations(folder, audit):
    audit["raw"], records = gas.fuel_rows(folder)
    groups = {}
    for name in FUELS:
        items = []
        for key, events in records[name].items():
            seq = [(t * 60, v or None) for t, v in gas.timeline(events, audit)]
            item = prepare(name, key, seq, 28 * DAY - 36000, 364 * DAY - 36000)
            if item is not None:
                items.append(item)
        origin = (1735689600 + 28 * DAY - 36000) * 1000
        groups[name] = replay(name, items, Timeline(336 * DAY, origin))
    return groups


def market(folder, name):
    if name in AWS:
        return monthly(folder, name)
    audit = Counter()
    return {
        "audit": audit,
        "groups": stations(folder, audit)
        if name == "fuel"
        else panels(folder, name, audit),
    }


def sources():
    text = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(text.count(tag) == 1)
    desc = "Simulated enrollment, budget entries, active prices at packet reads and competing alert policies."
    baselines = data.sources()
    prices = spot.sources()["prices"]
    inputs = {n: baselines[n] | {"changes": desc} for n in DIGITAL}
    inputs["fuel"] = gas.cross.qld.sources() | {"changes": desc}
    inputs["spot"] = prices | {
        "changes": desc,
        "files": {m: prices["files"][m] for m in AWS},
    }
    return {
        "script": data.digest(text.replace(tag, b"PIN = " + b'""')),
        "plan": data.digest(PLAN.read_bytes()),
        "additional": data.digest(
            PLAN.with_name("catch-renew-livecross-data-extension.ko.md").read_bytes()
        ),
        "inputs": inputs,
        "readers": {
            m.__name__: data.digest(Path(m.__file__).read_bytes())
            for m in (
                data,
                retail,
                gas,
                gas.cross,
                gas.cross.qld,
                spot,
                spot.signal,
                spot.signal.spot,
                data.wool,
                data.steam,
                data.steam.earlier,
                data.steam.earlier.source,
            )
        },
    }


def raw(folder):
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        futures = {name: pool.submit(market, folder, name) for name in FEEDS}
        return {
            "sources": sources(),
            "markets": {name: task.result() for name, task in futures.items()},
        }


def nonnegative(row):
    check(all(type(v) is int and v >= 0 for v in row.values()))


def verify_counts(r, items):
    nonnegative(r)
    check(set(r) == set(empty()) and r["items"] == items)
    active = r["visible"]
    check(r["visible"] <= r["events"])
    check(active == r["ever"] + r["repeat"] == r["itemsVisible"] + r["repeat"])
    check(active == r["samePriceRepeat"] + r["price"])
    check(active == r["endpoints"] + r["returned"] + r["afterUnknown"])
    check(active == r["adjacent"] + r["multi"])
    check(r["multiEndpoint"] + r["adjacent"] == r["endpoints"])
    check(r["multiOwn"] + r["adjacent"] == r["own"])
    check(r["latestLower"] + r["own"] <= active)
    check(r["same"] <= r["returned"] and r["oversize"] <= r["multi"])
    check(r["adjacent"] <= r["tail64"] <= r["tail8"] <= r["own"] <= active)
    check(max(r["pastPeers"], r["futurePeers"]) <= r["own"])
    check(
        max(r["endpoints"], r["tail64"]) <= r["either"] <= r["endpoints"] + r["tail64"]
    )
    check(r["ever"] <= r["price"] <= active)
    check(r["itemsVisible"] <= r["itemsWithEvents"] <= min(r["events"], items))
    check(r["falseEndpoint"] <= r["possibleExtra"] <= r["recoveries"] <= r["missing"])
    check(r["possibleExtra"] <= r["unproven"])
    check(r["duplicateItems"] <= min(r["duplicates"], items))
    check(r["reads"] >= r["inBudget"] == active + r["duplicates"] + r["unproven"])
    for m in METHODS:
        check(
            r[m + "MissAll"]
            <= r[m + "MissAny"]
            <= min(r["itemsVisible"], active - r[m])
        )
        check(r[m] + r[m + "MissAll"] >= r["itemsVisible"])
    for name in LIMITS:
        check(
            r[name + "Adjacent"]
            <= r[name + "Endpoint"]
            <= r[name + "Hit"]
            <= active - r["oversize"]
        )
        check(
            r[name + "Adjacent"] <= r["adjacent"]
            and r[name + "False"] <= r["falseEndpoint"]
        )
        check(r[name + "Endpoint"] <= r["endpoints"])
        check(
            r[name + "Adjacent"]
            <= r[name + "Tail"]
            <= min(r["tail64"], r[name + "Hit"])
        )
    for prefix in ("retained", "refreshed"):
        for field in ELIGIBILITY:
            check(r[prefix + "1" + field] <= r[prefix + field])


def verify_group(name, group):
    n = group["items"]
    check(n >= 64 and set(group["intervals"]) == set(map(str, paces(name))))
    first = group["intervals"][str(paces(name)[0])]
    for key, cell in group["intervals"].items():
        audit = cell["audit"]
        nonnegative(audit)
        check(audit["groups"] == (n + 63) // 64 and audit["last"] == (n - 1) % 64 + 1)
        check(
            audit["reads"]
            <= audit["frames"]
            == first["audit"]["frames"]
            <= group["changes"]
        )
        check(audit["over128"] <= audit["multi"] <= audit["reads"])
        check(
            audit["scheduled"] >= audit["reads"]
            and 0 <= audit["extraFrames"] <= audit["scheduled"]
        )
        for name2 in ("retained", "refreshed"):
            check(
                audit[name2 + "1"] <= audit[name2] <= audit["reads"] - audit["over128"]
            )
            check((name2 in cell["examples"]) == bool(audit[name2]))
        for example in cell["examples"].values():
            check(
                2 <= example["rows"] <= packet.MAX_ROWS
                and 1 <= example["columns"] <= 64
                and 0 < example["bytes"] <= 65536
            )
        for ratio in RATIOS:
            r = cell[str(ratio)]
            verify_counts(r, n)
            for field in (
                "events",
                "itemsWithEvents",
                "recoveries",
                "missing",
                "startsInside",
            ):
                check(r[field] == first[str(ratio)][field])
            if ratio == 100:
                check(r["startsInside"] == n)
            if int(key) == 1:
                check(r["tail64"] == r["endpoints"] == r["visible"] == r["events"])
                check(r["falseEndpoint"] == 0)


def verify(doc):
    check(doc["sources"] == sources() and set(doc["markets"]) == set(FEEDS))
    for name, source in doc["markets"].items():
        nonnegative(source["audit"])
        check(set(source["groups"]) == (set(FUELS) if name == "fuel" else {name}))
        if name in DIGITAL:
            check(
                source["audit"]["panels"]
                == len(doc["sources"]["inputs"][name]["files"])
            )
        if name in AWS:
            check(source["audit"]["usable"] == source["groups"][name]["items"])
        for key, group in source["groups"].items():
            verify_group(key, group)


def read():
    raw_data = OUT.read_bytes()
    check(data.digest(raw_data) == PIN)
    doc = json.loads(raw_data)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    for source in doc["markets"].values():
        for key, group in source["groups"].items():
            step = 4 if key in DIGITAL else 21600 if key in AWS else 43200
            r = group["intervals"][str(step)]["99"]
            print(
                key,
                f"{step} scans" if key in DIGITAL else f"{step // 3600}h",
                "active",
                r["visible"],
                "endpoint hits",
                r["endpoints"],
                "unproven",
                r["falseEndpoint"],
                "last board hits",
                r["tail64"],
                "refreshed with 1s delay",
                r["refreshed1Hit"],
            )


if __name__ == "__main__":
    main()

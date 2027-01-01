"""Extra opportunities without per-recipient delivery state. Aggregate data only."""

import argparse
import json
from bisect import bisect_right, insort
from collections import Counter
from fractions import Fraction
from pathlib import Path

from tools.sale_times import require, unique

from . import basis_delivery
from . import basis_demand as hist
from .fold import digest

PLAN = hist.PLAN.with_name("rebound-history-plan.ko.md")
OUT = hist.OUT.with_name("rebound-history.json")
PIN = "5b51055d73c3f0b16c7cc3c25c59ae6853765139b67285447b62d65c754059f0"
FOLLOW = PLAN.with_name("rebound-history-follow-plan.ko.md")
D = (1, 2, 3, 4, 5, 68)
B = (1, 2, 4)
MODES = ("ten", "often")
MONTHS = hist.MONTHS
N = hist.source.N


def rank(observations):
    """Ties count. At most five minima are needed for depths one to five."""
    prior = []
    for tick, price in observations:
        yield tick, price, 1 + bisect_right(prior, price)
        insort(prior, price)
        if len(prior) > 5:
            prior.pop()


def bursts(ledger):
    prior = []
    result = {length: [] for length in B}
    for tick, price, _ in ledger:
        times = [t for t, v in prior if v <= price]
        span = times[-1] - times[0] + 1 if times else 0
        for length in B:
            if span <= length:
                result[length].append(tick)
        prior.append((tick, price))
    return result


def labels():
    return {
        "stats": Counter(
            pairs=0, publishers=0, hits=0, single=0, lower=0, equal=0, higher=0, soon=0
        ),
        "depth": {
            str(k): {
                "posts": 0,
                "attempts": 0,
                "hist": [0] * 69,
                "skips": [[0, 0, 0] for _ in range(3)],
            }
            for k in D
        },
        "blackout": {
            str(b): {
                "blocked": 0,
                "later": 0,
                "pulls": 0,
                "posts": 0,
                "attempts": 0,
                "policies": {
                    k: [0, 0] for k in ["1", "2", "3", "4", "5", "68", "pull", "burst"]
                },
            }
            for b in B
        },
    }


def compare(out, eligible, phase, stride, n=N):
    """Enumerate common clock outages independently of what a device wants."""
    due = [t for t, _, _ in eligible]
    first = due[0] if due else n
    if due:
        out["stats"]["hits"] += 1
        if len(due) == 1:
            out["stats"]["single"] += 1
        else:
            a, b = eligible[0][1], eligible[1][1]
            out["stats"]["lower" if b < a else "higher" if b > a else "equal"] += 1
            out["stats"]["soon"] += int(due[1] - due[0] == stride)
    offered = {str(k): [t for t, _, r in eligible if r <= k] for k in D}
    for k, ts in offered.items():
        policy = out["depth"][k]
        policy["hist"][len(ts)] += 1
        for i, cell in enumerate(policy["skips"], 1):
            if len(due) > i:
                cell[0] += 1
                t = next((v for v in ts if v >= due[i]), n)
                cell[1] += int(t == due[i])
                cell[2] += int(t < n)
    # For a currently eligible price, every lower or equal price necessarily
    # qualified too. Ineligible observations cannot change its coverage span.
    extra = bursts(eligible)
    for length in B:
        offered["burst"] = extra[length]
        record = out["blackout"][str(length)]
        for start in range(min(n, first + 1)):
            end = start + length
            # Before checking any prices, on reconnect read the current table
            # once if at least one scheduled contact would have been missed.
            missed = start + (phase - start) % stride
            resume = end + (phase - end) % stride
            do_pull = missed < end and resume < n
            record["pulls"] += int(do_pull)
            if first == n or first >= end:
                continue
            record["blocked"] += 1
            target = next((t for t in due if t >= end), n)
            if target == n:
                continue
            record["later"] += 1
            for name, cell in record["policies"].items():
                t = next(
                    (t for t in offered["1" if name == "pull" else name] if t >= end), n
                )
                if name == "pull" and do_pull and target == resume:
                    t = target
                cell[0] += int(t == target)
                cell[1] += int(t < n)


def monthly(root, month):
    _, initial, rows, slots = hist.source.load(root, month)
    free = {
        item
        for item in initial
        if hist.source.source.lead.pool.assignment("unsignalled-products", item)[0] < 5
    }
    data = {}
    for mode in MODES:
        stats = labels()
        stride = hist.source.SCENARIOS[mode][1]
        books = {}
        for draw, phase, item, cap in rows:
            if draw >= 10:
                continue
            phase %= stride
            p = (item, phase)
            if p not in books:
                observed = hist.announcements(slots, item, item in free, phase, stride)
                ledger = list(rank((r[0], r[3]) for r in observed))
                require(
                    [r[0] for r in observed if r[6]]
                    == [t for t, _, s in ledger if s == 1]
                )
                emitted = {str(k): sum(s <= k for _, _, s in ledger) for k in D}
                volumes = {str(b): len(events) for b, events in bursts(ledger).items()}
                books[p] = ledger, emitted, volumes
                for b, count in volumes.items():
                    stats["blackout"][b]["posts"] += count
                stats["stats"]["publishers"] += 1
                for k, count in emitted.items():
                    stats["depth"][k]["posts"] += count
            ledger, emitted, volumes = books[p]
            for b, count in volumes.items():
                stats["blackout"][b]["attempts"] += count
            for k, count in emitted.items():
                stats["depth"][k]["attempts"] += count
            stats["stats"]["pairs"] += 1
            compare(stats, [r for r in ledger if r[1] <= cap], phase, stride)
        data[mode] = stats
    print(month, *(data[k]["stats"]["hits"] for k in MODES), flush=True)
    return data


def sources():
    return {
        p.name: digest(p)
        for p in (
            PLAN,
            FOLLOW,
            hist.OUT,
            basis_delivery.OUT,
            Path(hist.__file__),
            Path(hist.source.__file__),
        )
    }


def build(root):
    return {
        "sources": sources(),
        "months": {month: monthly(root, month) for month in MONTHS},
    }


def add(rows):
    first = rows[0]
    if type(first) is int:
        return sum(rows)
    if isinstance(first, list):
        return [add(part) for part in zip(*rows, strict=True)]
    return {k: add([r[k] for r in rows]) for k in first}


def aggregate(data, mode):
    return add([r[mode] for r in data["months"].values()])


def independent(cell, loss):
    """Expected first and eventual successes given independent per-attempt loss."""
    require(0 <= loss <= 1)
    p = Fraction(loss)
    counts = cell["hist"]
    return (
        sum(counts[1:]) * (1 - p),
        sum(n * (1 - p**i) for i, n in enumerate(counts) if n),
    )


def cost(row, attempts, hits, extra=0):
    """One request per attempt, 3 per enrollment, merchant and private cart."""
    return 3 * (row["stats"]["pairs"] + row["seller"] + hits) + attempts + extra


def totals(data, mode):
    row = aggregate(data, mode)
    counts, prices = hist.aggregate(hist.load(), "waiver", mode)
    require(row["stats"]["pairs"] == counts["pairs"])
    row["seller"] = prices["full", "1", 1]
    return row


def disruption(row, b, policy):
    """Average over all equally weighted outage start ticks, including sale-end truncation."""
    h = row["blackout"][str(b)]
    first = row["stats"]["hits"] - Fraction(h["blocked"], N)
    if policy == "burst":
        attempts = h["attempts"]
    else:
        attempts = row["depth"]["1" if policy == "pull" else policy]["attempts"]
    extra = Fraction(h["pulls"], N) if policy == "pull" else 0
    hits = first + Fraction(h["policies"][policy][1], N)
    return first, hits, cost(row, attempts, hits, extra)


def check(data):
    require(data["sources"] == sources() and tuple(data["months"]) == MONTHS)
    old = hist.load()
    controls = basis_delivery.load()
    for m, monthly_result in data["months"].items():
        require(tuple(monthly_result) == MODES)
        for mode, report in monthly_result.items():
            prev = old[m]["delivery"][mode]
            bins = controls["months"][m][mode]
            stats = report["stats"]
            require(
                stats["pairs"] == sum(bins["sent_hits"])
                and stats["hits"] == prev["hits"]
            )
            require(stats["publishers"] == prev["ledgers"])
            require(stats["single"] == bins["ack_hits"][1])
            require(
                sum(stats[k] for k in ("lower", "higher", "equal", "single"))
                == stats["hits"]
            )
            require(stats["soon"] <= stats["hits"] - stats["single"])
            depths = report["depth"]
            require(
                depths["1"]["hist"] == bins["sent_hits"]
                and depths["68"]["hist"] == bins["ack_hits"]
            )
            last = 0
            for k in D:
                cell = depths[str(k)]
                require(
                    last
                    <= cell["posts"]
                    <= cell["attempts"]
                    == sum(bins["ack_end"][:k])
                )
                last = cell["posts"]
                require(
                    len(cell["hist"]) == N + 1
                    and sum(cell["hist"]) == stats["pairs"]
                    and sum(cell["hist"][1:]) == stats["hits"]
                )
                for i, (possible, now, late) in enumerate(cell["skips"], 1):
                    require(
                        possible == sum(bins["ack_hits"][i + 1 :])
                        and 0 <= now <= late <= possible
                    )
                    require(i >= k or possible == now)
            for b in B:
                block = report["blackout"][str(b)]
                require(0 <= block["later"] <= block["blocked"] <= stats["hits"] * b)
                require(block["pulls"] <= stats["pairs"] * N)
                for name in ("posts", "attempts"):
                    require(
                        depths["2"][name] <= block[name] <= depths[str(b + 1)][name]
                    )
                for k, (now, late) in block["policies"].items():
                    require(0 <= now <= late <= block["later"])
                    if k == "burst" or k.isdigit() and int(k) > b:
                        require(now == block["later"])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cosmetics", type=Path)
    args = p.parse_args()
    data = load()
    if args.cosmetics:
        require(build(args.cosmetics) == data)
    for mode in MODES:
        r = totals(data, mode)
        print(mode, r["stats"])
        for k, d in r["depth"].items():
            print(
                k,
                d["posts"],
                d["attempts"],
                cost(r, d["attempts"], r["stats"]["hits"]),
                d["skips"][0],
            )
    print("Four months and two cadences verified.")


if __name__ == "__main__":
    main()

"""Count per-account same-second batches with optional wall-clock polling."""

import argparse
import random
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

from . import lantern_flare_history as f

DAY = f.DAY
history = f.history


def union(intervals):
    end = None
    count = 0
    for a, b in sorted(intervals):
        if end is None or a >= end:
            count += b - a
            end = b
        elif b > end:
            count += b - end
            end = b
    return count


def batches(items):
    exact = defaultdict(list)
    aligned = []
    starts = set()
    ends = set()
    sends = set()
    reads = set()
    for start, n, m, end, used, signals in items:
        q, r = divmod(start, 300)
        starts.add(start)
        ends.add(end)
        if used:
            reads.add(end)
        sends.update(signals)
        if n:
            exact[r].append((q + 1, q + 1 + n))
        if m:
            aligned.append((q + 1, q + 1 + m))
    return Counter(
        initial=len(starts),
        drop=len(ends),
        reads=len(reads),
        sent=len(sends),
        exact=sum(union(v) for v in exact.values()),
        aligned=union(aligned),
    )


def product(rows, last, seed, schedules, counts):
    rows.sort()
    users = {}
    timeline = {}
    ticks = []
    prices = []
    rng = random.Random(seed)
    for t, group in groupby(rows, key=lambda e: e[0]):
        samples = []
        for _, kind, user, price in group:
            u = users.get(user)
            if kind == 0:
                samples.append(price)
                if u is None:
                    users[user] = [t, bool(price), t + DAY, False]
                    continue
            if u is None:
                continue
            if u[0] == t:
                if kind:
                    u[3] = True
                elif price:
                    u[1] = True
            elif t < u[2]:
                u[2] = t
        if samples:
            timeline[t] = value = history.one(samples)
            if not prices or value != prices[-1][1]:
                drop = bool(prices) and rng.random() < 0.10
                prices.append((t, value, drop))
                ticks.append(t)
    again = random.Random("resend/" + str(seed))
    retries = [(again.random() < 0.10, again.random() < 0.10) for _ in ticks]

    for user, (start, known, stop, tied) in users.items():
        if start + DAY > last or tied or not known or not timeline[start]:
            continue
        left = bisect_right(ticks, start)
        aligned = start - start % 300
        n = (stop - 1 - start) // 300
        m = (stop - 1 - aligned) // 300
        hit = stop
        sent = ()
        if left < len(ticks) and ticks[left] < stop:
            right = bisect_right(ticks, stop - 1, lo=left)
            changes = prices[left:right]
            limit = timeline[start] * 95 // 100
            a, n, *_ = f.evaluate(changes, start, stop, limit, 300, 0, False)
            b, m, *_ = f.evaluate(changes, aligned, stop, limit, 300, 0, False)
            hit, _, checks, attempts, _ = f.resend(
                changes, retries[left:right], stop, limit, False
            )
            sent = tuple(
                t + off
                for t, _, _ in changes
                for off in (0, 30, 60)
                if t + off < stop and t + off <= hit
            )
            f.require(len(sent) == attempts and checks == int(hit < stop))
            target = f.opportunity(changes, limit, stop)
            if target:
                _, end = target
                counts["exact_hit"] += a < end
                counts["aligned_hit"] += b < end
                counts["copy_hit"] += hit < end
                counts["both"] += b < end and hit < end
        schedules[user].append((start, n, m, hit, hit < stop, sent))


def replay(job):
    schedules = defaultdict(list)
    counts = Counter()

    def add(rows, last, _data, seed):
        product(rows, last, seed, schedules, counts)

    with patch.object(f, "product", add):
        key, part = f.replay(job)
    ref = f.load()["parts"][key]
    f.require(part["coverage"]["rows"] == ref["coverage"]["rows"])
    for items in schedules.values():
        counts.update(batches(items))
        counts["watches"] += len(items)
        counts["raw"] += sum(t[1] for t in items)
        counts["raw_aligned"] += sum(t[2] for t in items)
        counts["raw_sent"] += sum(len(t[5]) for t in items)
    f.require(counts["watches"] == ref["coverage"]["watches"])
    f.require(counts["raw"] == ref["poll300"]["scheduled"])
    f.require(counts["raw_sent"] == ref["copies"]["sends"])
    f.require(counts["exact_hit"] == ref["poll300"]["first"])
    f.require(counts["copy_hit"] == ref["copies"]["first"])
    return key, counts


def collect(root, workers):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        return dict(pool.map(replay, [(root, k) for k in history.old.src.SOURCES]))


# Anonymous per-file counts. No traces leave the product/account replay.
NAMES = [
    "initial",
    "exact",
    "aligned",
    "drop",
    "reads",
    "sent",
    "raw_aligned",
    "aligned_hit",
    "both",
]
PARTS = {
    "nov": (
        1467700,
        305096550,
        116703686,
        1457612,
        41810,
        154252,
        311349048,
        41780,
        41725,
    ),
    "oct": (1354933, 279703566, 111416731, 1348043, 435, 1420, 285120834, 435, 435),
    "dec": (1251848, 269417562, 115114347, 1245756, 655, 6295, 274334918, 651, 651),
    "jan": (1449483, 311107132, 127664228, 1442536, 436, 4199, 316999665, 436, 436),
    "feb": (1378305, 295239736, 121732473, 1372216, 3215, 16745, 302153648, 3207, 3207),
    "electronics": (552425, 125042760, 100702335, 552388, 0, 0, 125701506, 0, 0),
}


def pack(data):
    return {key: tuple(rec[k] for k in NAMES) for key, rec in data.items()}


def load():
    source = f.load()["parts"]
    f.require(set(source) == set(PARTS))
    total = Counter()
    for key, values in PARTS.items():
        f.require(all(type(v) is int and v >= 0 for v in values))
        row = Counter(dict(zip(NAMES, values, strict=True)))
        base = source[key]
        c = base["coverage"]
        copied = base["copies"]["first"]
        f.require(
            0 < row["initial"] <= c["watches"] and 0 < row["drop"] <= c["watches"]
        )
        f.require(row["reads"] <= copied and row["sent"] <= base["copies"]["sends"])
        f.require(row["exact"] <= base["poll300"]["scheduled"])
        f.require(row["aligned"] <= row["raw_aligned"] <= 288 * c["watches"])
        f.require(row["both"] <= min(copied, row["aligned_hit"]))
        f.require(row["aligned_hit"] + copied - row["both"] <= c["opportunity"])
        total.update(row)
    return total


def costs(data, setup=1, send=1):
    f.require(setup >= 0 and send >= 0)
    base = data["initial"]
    copies = base + data["reads"] + setup * (base + data["drop"]) + send * data["sent"]
    return base + data["exact"], base + data["aligned"], copies


def setup_limit(data, factor, send):
    """Largest setup cost per registration/cancellation compatible with a target ratio."""
    f.require(factor > 0 and send >= 0)
    _, periodic, fixed = costs(data, 0, send)
    return (periodic / factor - fixed) / (data["initial"] + data["drop"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    row = load()
    if args.archives is not None:
        f.require(pack(collect(args.archives, args.workers)) == PARTS)
        print("All six files match.")
    print(dict(row))
    for setup, send in ((1, 1), (0.25, 1), (0, 1), (1, 10)):
        exact, aligned, copies = costs(row, setup, send)
        print(setup, send, exact, aligned, copies, exact / copies, aligned / copies)
    for factor in (10, 100):
        print("Setup limit", factor, setup_limit(row, factor, 1))


if __name__ == "__main__":
    main()

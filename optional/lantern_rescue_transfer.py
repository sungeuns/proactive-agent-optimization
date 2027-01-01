"""Out-of-time evaluation of one scheduled fallback after a lost change signal."""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import accumulate, groupby
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

from . import lantern_flare_history as f

MONTHS = ("oct", "nov", "dec", "jan", "feb")
SIZE = 96
GRID = f.DAY // SIZE
PLAN = f.PLAN.with_name("lantern-rescue-transfer-plan.ko.md")
OUT = f.REPORT.parent.parent / "lantern-rescue-transfer.json"
PIN = "2934e0fd208c7c99071923018e6e0db64e813d43cc35c2772b1c3bdece8f45e6"
require = f.require


class Ranges:
    """Difference arrays for all timer candidates, counting whole-second UTC times."""

    def __init__(self):
        self.relative = [0] * (SIZE + 1)
        self.utc = [0] * (SIZE + 1)

    def add(self, start, lo, hi, weight=1):
        """Add [lo,hi) within (start,start+24h) to both timer families."""
        if lo >= hi:
            return
        a = (lo - start + GRID - 1) // GRID
        b = (hi - start + GRID - 1) // GRID
        self.relative[a] += weight
        self.relative[b] -= weight
        left = (lo + GRID - 1) // GRID
        right = (hi + GRID - 1) // GRID
        a, b = left % SIZE, right % SIZE
        self.utc[a] += weight
        self.utc[b] -= weight
        if right // SIZE != left // SIZE:
            self.utc[0] += weight
            self.utc[SIZE] -= weight

    def values(self):
        return {
            "relative": list(accumulate(self.relative))[1:-1],
            "utc": list(accumulate(self.utc))[:-1],
        }


class Replay:
    def __init__(self):
        self.cost = Ranges()
        self.gain = Ranges()
        self.prompt = Ranges()
        self.before_return = Ranges()
        self.stats = Counter()
        self.original = f.product

    def product(self, rows, last, data, seed):
        # Original logic handles changes and pins its complete first-view population.
        self.original(rows, last, data, seed)
        # The original idle histogram drops UTC phase. Rebuild all watch intervals
        # independently from the same sorted stream, then subtract early stops.
        users = {}
        known = {}
        for t, group in groupby(rows, key=lambda e: e[0]):
            samples = []
            for _, kind, user, amount in group:
                u = users.get(user)
                if not kind:
                    samples.append(amount)
                    if u is None:
                        users[user] = [t, bool(amount), t + f.DAY, False]
                        continue
                if u is None:
                    continue
                if u[0] == t:
                    if kind:
                        u[3] = True
                    elif amount:
                        u[1] = True
                elif t < u[2]:
                    u[2] = t
            if samples:
                known[t] = f.history.one(samples)
        for start, valid, stop, tied in users.values():
            if start + f.DAY <= last and valid and known[start] and not tied:
                self.cost.add(start, start + 1, stop)
                self.stats["watches"] += 1
                self.stats["return"] += stop < start + f.DAY

    def watch(self, data, changes, start, stop, price, times, retries):
        limit = 95 * price // 100
        hit, _, extra, sends, lost = f.evaluate(
            changes, start, stop, limit, *f.ARMS["loss"]
        )
        self.stats.update(change=1, extra=extra, sends=sends, lost=lost)
        target = f.opportunity(changes, limit, stop)
        if not target:
            require(hit == stop)
            return
        begin, end = target
        self.stats["opportunity"] += 1
        if hit == stop:
            self.gain.add(start, begin, end)
            self.prompt.add(start, begin, min(begin + 900, end))
            if stop < start + f.DAY:
                self.before_return.add(start, begin, end)
        else:
            require(begin <= hit < end and extra == 1)
            self.stats["first"] += 1
            # This watch has just one baseline signal check, in its first window.
            # Any timer on/after the opening replaces that check or is canceled.
            self.cost.add(start, begin, stop, -1)


def replay(job):
    demo = Replay()
    with patch.object(f, "product", demo.product), patch.object(f, "watch", demo.watch):
        key, counts = f.replay(job)
    ref = f.load()["parts"][key]
    require(counts["coverage"]["rows"] == ref["coverage"]["rows"])
    for metric in ("watches", "return", "change", "opportunity"):
        require(demo.stats[metric] == ref["coverage"][metric])
    for metric in ("first", "extra", "sends", "lost"):
        require(demo.stats[metric] == ref["loss"][metric])
    require(ref["loss"]["later"] == 0 and ref["loss"]["extra"] == ref["loss"]["first"])
    print("Replayed", key, dict(demo.stats), flush=True)
    return key, {
        "gain": demo.gain.values(),
        "cost": demo.cost.values(),
        "under900": demo.prompt.values(),
        "before_return": demo.before_return.values(),
    }


def collect(root, workers):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, k) for k in MONTHS]))
    return {"parts": parts, "source": f.PIN, "plan": f.history.digest(PLAN)}


def verify(data):
    original = f.load()["parts"]
    require(set(data) == {"source", "plan", "parts"})
    require(data["source"] == f.PIN and data["plan"] == f.history.digest(PLAN))
    require(set(data["parts"]) == set(MONTHS))
    for month, part in data["parts"].items():
        base = original[month]
        cap = base["coverage"]
        require(set(part) == {"gain", "cost", "under900", "before_return"})
        for row in part.values():
            require(set(row) == {"utc", "relative"})
            for mode, values in row.items():
                require(
                    type(values) is list
                    and len(values) == SIZE - int(mode == "relative")
                )
                require(
                    all(type(x) is int and 0 <= x <= cap["watches"] for x in values)
                )
        for mode in ("relative", "utc"):
            for gain, cost, quick, back in zip(
                *(part[k][mode] for k in ("gain", "cost", "under900", "before_return")),
                strict=True,
            ):
                require(
                    max(quick, back)
                    <= gain
                    <= min(cost, cap["opportunity"] - base["loss"]["first"])
                )
                require(back <= cap["before_return"] - base["loss"]["before_return"])
                require(
                    gain - back
                    <= cap["opportunity"]
                    - cap["before_return"]
                    - base["loss"]["first"]
                    + base["loss"]["before_return"]
                )


def load():
    require(f.history.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    require(f.raw(doc) == OUT.read_bytes())
    verify(doc)
    return doc


def select(parts, months, mode, metric="gain"):
    if not months or mode not in ("utc", "relative"):
        raise ValueError("Missing training distribution")

    def score(i):
        return (
            -sum(parts[m][metric][mode][i] for m in months),
            sum(parts[m]["cost"][mode][i] for m in months),
            i,
        )

    return min(range(SIZE - int(mode == "relative")), key=score)


def score(doc):
    parts = doc["parts"]
    source = f.load()["parts"]
    report = {}
    for i, month in enumerate(MONTHS[1:], 1):
        base = source[month]
        row = report[month] = {
            "eligible": base["coverage"]["opportunity"],
            "first": base["loss"]["first"],
            "watches": base["coverage"]["watches"],
            "calendars": {},
        }
        for mode in ("relative", "utc"):
            times = {
                "fixed": SIZE // 2 - int(mode == "relative"),
                "last": select(parts, MONTHS[i - 1 : i], mode),
                "past": select(parts, MONTHS[:i], mode),
                "post": select(parts, (month,), mode),
                "prompt": select(parts, MONTHS[i - 1 : i], mode, "under900"),
                "return": select(parts, MONTHS[i - 1 : i], mode, "before_return"),
            }
            for policy, index in times.items():
                key = mode + "_" + policy
                row["calendars"][key] = {
                    "minute": (index + int(mode == "relative")) * GRID // 60,
                    **{k: v[mode][index] for k, v in parts[month].items()},
                }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    doc = load()
    if args.archives is not None:
        require(f.raw(collect(args.archives, args.workers)) == f.raw(doc))
    rows = score(doc)
    for month, row in rows.items():
        print(month, row["eligible"], row["first"], row["watches"])
        for k, v in row["calendars"].items():
            print(k, dict(v))


if __name__ == "__main__":
    main()

"""Measure local matching without a service, network, user records or live checkouts."""

import argparse
import gc
import json
import platform
import random
import time
import tracemalloc
from bisect import bisect_left
from pathlib import Path
from statistics import median

from tools.basket_choice import verify_quote
from tools.rule_match import Edits, Index, require, rule_values, validate

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/rule-match.json"
SIZES = (64, 2000, 100000)
GROUPS = ("rare", "busy", "narrow", "switch", "fixed")
N, REPS, SEED = 64, 5, 3701


class Scan:
    """Direct comparison with fixed arithmetic and permanently over-cap rows removed."""

    def __init__(self, watches):
        self.prices, self.nets, room = validate(watches)
        self.rows = [
            (i, p, self.nets[i], room[i])
            for i, p in enumerate(self.prices)
            if room[i] >= 0
        ]

    def match(self, rule):
        before, minimum, fee = rule_values(rule, self.prices, self.nets)
        if before:
            return {i for i, p, _, r in self.rows if p >= minimum or r >= fee}
        return {i for i, _, n, r in self.rows if n >= minimum or r >= fee}

    def entered(self, previous, current):
        before, low, charge = rule_values(previous, self.prices, self.nets)
        new, minimum, fee = rule_values(current, self.prices, self.nets)
        if before == new:
            if low <= minimum and charge <= fee:
                return set()
            if before:
                return {
                    i
                    for i, p, _, r in self.rows
                    if r < charge and p < low and (p >= minimum or r >= fee)
                }
            if fee == charge:
                return {i for i, _, n, r in self.rows if minimum <= n < low and r < fee}
            return {
                i
                for i, _, n, r in self.rows
                if r < charge and n < low and (n >= minimum or r >= fee)
            }
        if before:
            return {
                i
                for i, p, n, r in self.rows
                if r < charge and p < low and (n >= minimum or r >= fee)
            }
        return {
            i
            for i, p, n, r in self.rows
            if r < charge and n < low and (p >= minimum or r >= fee)
        }


class Fixed:
    """A narrower comparator when only the minimum ever changes in this zone."""

    def __init__(self, watches):
        self.prices, self.nets, room = validate(watches)
        self.always = {i for i, r in enumerate(room) if r >= 15000}
        self.ids = sorted(
            (i for i, r in enumerate(room) if 0 <= r < 15000), key=self.nets.__getitem__
        )
        self.keys = list(map(self.nets.__getitem__, self.ids))

    def cut(self, rule):
        before, minimum, fee = rule_values(rule, self.prices, self.nets)
        require(not before and fee == 15000)
        return bisect_left(self.keys, minimum)

    def match(self, rule):
        return self.always.union(self.ids[self.cut(rule) :])

    def entered(self, previous, current):
        return set(self.ids[self.cut(current) : self.cut(previous)])


def group(size, seed=SEED):
    rng = random.Random(seed)
    rows = []
    for _ in range(size):
        p = rng.randint(35000, 160000)
        d = rng.randint(1, 20000)
        rows.append((p, d, p - d + rng.randrange(-5000, 15000)))
    return rows


def sequence(key):
    rng = random.Random(SEED + 1 + GROUPS.index(key))
    out = []
    while len(out) <= N:
        if key == "rare":
            minimum, fee = rng.randint(155300, 159700), rng.randint(14850, 15150)
        elif key == "busy":
            minimum, fee = rng.randint(40000, 50000), rng.randint(4000, 8000)
        elif key == "narrow":
            minimum, fee = rng.randint(99500, 100500), rng.randint(8970, 9030)
        elif key == "switch":
            minimum, fee = rng.randint(99500, 100500), 9000
        else:
            minimum, fee = rng.randint(99500, 100500), 15000
        item = {
            "minimum": minimum,
            "fee": fee,
            "before_coupon": key == "switch" and len(out) % 2 == 1,
        }
        if item not in out:
            out.append(item)
    return out


def methods(key):
    return {"index": Index, "scan": Scan} | ({"fixed": Fixed} if key == "fixed" else {})


def accuracy(watches, key, series):
    algs = [constructor(watches) for constructor in methods(key).values()]
    counts = []
    previous = None
    for j, rule in enumerate(series):
        oracle = algs[1].match(rule)
        for algo in algs:
            require(algo.match(rule) == oracle)
        if j:
            additions = oracle - previous
            for algo in algs:
                require(algo.entered(series[j - 1], rule) == additions)
            counts.append([len(oracle), len(additions)])
        previous = oracle
    return counts


def measure(fn, *args):
    start = time.perf_counter_ns()
    cpu = time.process_time_ns()
    result = fn(*args)
    cpu = time.process_time_ns() - cpu
    elapsed = time.perf_counter_ns() - start
    return result, [elapsed, cpu]


def full(algo, series):
    return sum(len(algo.match(r)) for r in series[1:])


def delta(algo, series):
    return sum(
        len(algo.entered(a, b))
        for a, b in zip(series, series[1:], strict=False)  # noqa: RUF007 (keep measured iteration)
    )


def once(algo, first):
    return len(algo.match(first))


def round_trip(watches, variant, series, counts, iteration):
    gc.collect()
    gc.disable()
    try:
        obj, build = measure(variant, watches)
        _, initial = measure(once, obj, series[0])
        result = {"build": build, "initial": initial}
        order = [("full", full, 0), ("delta", delta, 1)]
        if iteration % 2:
            order.reverse()
        for name, fn, i in order:
            n, timing = measure(fn, obj, series)
            require(n == sum(row[i] for row in counts))
            result[name] = timing
        return result
    finally:
        gc.enable()


def memory(watches, variant):
    gc.collect()
    tracemalloc.start()
    try:
        obj = variant(watches)
        sizes = tracemalloc.get_traced_memory()
        del obj
        return list(sizes)
    finally:
        tracemalloc.stop()


def trial(watches, key):
    series = sequence(key)
    counts = accuracy(watches, key, series)
    variants = methods(key)
    raw = {name: [] for name in variants}
    names = list(variants)
    for i in range(REPS):
        for name in names:
            raw[name].append(round_trip(watches, variants[name], series, counts, i))
        names = names[1:] + names[:1]
    return {"counts": counts, "timings": raw}


def stale():
    watches = group(100000)
    rule = {"fee": 15000, "minimum": 100000, "before_coupon": False}
    root = Index(watches).match(rule)
    result = {}
    for k in ("coupon", "price"):
        actual = list(watches)
        for i in range(0, len(watches), 10):
            p, d, c = watches[i]
            actual[i] = (p + 10000, d, c) if k == "price" else (p, 1, c)
        fresh = Scan(actual).match(rule)
        require(fresh == Index(actual).match(rule))
        result[k] = {
            "projected": len(root),
            "actual": len(fresh),
            "missed": len(fresh - root),
            "unnecessary": len(root - fresh),
        }
    return result


def carts():
    observed = json.loads((ROOT / "results/change-controls.json").read_bytes())
    require(observed["orders"] == 0)
    idx = Index([(100000, d, 100000) for d in (1, 10000)])
    hits = []
    for row in observed["rows"]:
        truth = set()
        for i, (d, q) in enumerate(zip((1, 10000), row["quotes"], strict=True)):
            _, cost = verify_quote(q, "UTC", 100000, d, "required")
            if cost <= 100000:
                truth.add(i)
        require(truth == idx.match(row["rule"]))
        hits.append(sorted(truth))
    return hits


def run():
    report = {
        "python": platform.python_version(),
        "clock_ns": ["elapsed", "cpu"],
        "seed": SEED,
        "zones": {},
    }
    for size in SIZES:
        watches = group(size)
        report["zones"][str(size)] = {}
        for key in GROUPS:
            print("Checking", size, key, flush=True)
            report["zones"][str(size)][key] = trial(watches, key)
    report["build_bytes"] = {
        k: memory(watches, cls) for k, cls in methods("fixed").items()
    }
    report["stale"] = stale()
    report["carts"] = carts()
    return report


def rates(timings, method, output, clock=1):
    raw = timings[method]
    setup = median(row["build"][clock] + row["initial"][clock] for row in raw)
    recurring = median(row[output][clock] for row in raw)
    batch = median(
        row["build"][clock] + row["initial"][clock] + row[output][clock] for row in raw
    )
    return setup, recurring, batch


def comparison(raw, output, clock=1, alternative="scan"):
    prep, work, batch = rates(raw, "index", output, clock)
    base, cost, direct = rates(raw, alternative, output, clock)
    crossing = None
    if work < cost:
        crossing = max(1, ((prep - base) * N) // (cost - work) + 1)
    return {"warm": cost / work, "batch": direct / batch, "break_even": crossing}


def check(report):
    require(report["clock_ns"] == ["elapsed", "cpu"] and report["seed"] == SEED)
    require(report["carts"] == carts() and len(report["carts"]) == 15)
    require(report["stale"] == stale())
    require(set(report["zones"]) == set(map(str, SIZES)))
    for name in methods("fixed"):
        retained, peak = report["build_bytes"][name]
        require(0 < retained <= peak)
    for size in SIZES:
        section = report["zones"][str(size)]
        require(set(section) == set(GROUPS))
        for key in GROUPS:
            sample = section[key]
            require(len(sample["counts"]) == N)
            require(all(0 <= d <= n <= size for n, d in sample["counts"]))
            require(set(sample["timings"]) == set(methods(key)))
            for values in sample["timings"].values():
                require(len(values) == REPS)
                for row in values:
                    require(set(row) == {"build", "initial", "full", "delta"})
                    require(
                        all(
                            len(pair) == 2
                            and all(type(x) is int and x > 0 for x in pair)
                            for pair in row.values()
                        )
                    )
    return report


def show(doc):
    print("CPU comparison: warmed, 64 with build, sustained crossover")
    for size in SIZES:
        section = doc["zones"][str(size)]
        for key in GROUPS:
            sample = section[key]
            diff = [
                comparison(sample["timings"], output) for output in ("full", "delta")
            ]
            print(
                size,
                key,
                *[
                    tuple(
                        round(v, 2) if v is not None else None for v in result.values()
                    )
                    for result in diff
                ],
            )
    print(doc["build_bytes"], doc["stale"])


LONG = ROOT / "results/rule-match-edits.json"
KNOWN = ROOT / "results/rule-match-known.json"
HORIZON = 1024


class LiveScan:
    """Direct comparator with point updates and prefiltered, precomputed live rows."""

    bounded = False

    def __init__(self, watches):
        self.prices, self.nets, room = validate(watches)
        self.active = {}
        self.subset = {}
        for i, r in enumerate(room):
            if r >= 0:
                self.put(i, self.prices[i], self.nets[i], r)

    def put(self, i, p, n, r):
        self.active[i] = (i, p, n, r)
        if self.bounded and (p >= 155300 or r >= 14850):
            self.subset[i] = self.active[i]

    def replace(self, i, row):
        require(type(i) is int and 0 <= i < len(self.prices))
        if row is not None:
            p, n, r = validate([row])
        self.active.pop(i, None)
        self.subset.pop(i, None)
        if row is not None:
            self.prices[i] = p[0]
            self.nets[i] = n[0]
            if r[0] >= 0:
                self.put(i, p[0], n[0], r[0])

    def match(self, rule):
        before, minimum, fee = rule_values(rule, self.prices, self.nets)
        rows = (
            self.subset
            if self.bounded and minimum >= 155300 and fee >= 14850
            else self.active
        )
        if before:
            return {i for i, p, _, r in rows.values() if p >= minimum or r >= fee}
        return {i for i, _, n, r in rows.values() if n >= minimum or r >= fee}


class Bounded(LiveScan):
    bounded = True


class KnownAfter(LiveScan):
    """Assume only after-coupon tests and two floors. Fall back on exceptions."""

    def put(self, i, p, n, r):
        self.active[i] = (i, p, n, r)
        if n >= 155300 or r >= 14850:
            self.subset[i] = self.active[i]

    def match(self, rule):
        before, minimum, fee = rule_values(rule, self.prices, self.nets)
        if before or minimum < 155300 or fee < 14850:
            return super().match(rule)
        return {i for i, _, n, r in self.subset.values() if n >= minimum or r >= fee}


def stream(mixed):
    watches = group(100000, seed=3751)
    rng = random.Random(3752)
    positions = rng.sample(range(len(watches)), HORIZON)
    changes = []
    for step, i in enumerate(positions, 1):
        p, d, c = watches[i]
        row = [(p, d, c + 15000), (p, 1, c), (p + 10000, d, c), None][step % 4]
        minimum, fee = rng.randint(155300, 159700), rng.randint(14850, 15150)
        if mixed and step % 32 == 0:
            minimum, fee = 100000, 9500
        changes.append(
            (i, row, {"minimum": minimum, "fee": fee, "before_coupon": False})
        )
    return watches, changes


LONG_METHODS = {"patch": Edits, "scan": LiveScan, "bounded": Bounded}
KNOWN_METHODS = {"patch": Edits, "known_after": KnownAfter, "bounded": Bounded}
START = {"minimum": 158000, "fee": 15000, "before_coupon": False}


def replay_changes(watches, changes, variants=LONG_METHODS):
    methods = [f(watches) for f in variants.values()]
    reference = LiveScan(watches)
    exact = 0
    for obj in methods:
        require(obj.match(START) == reference.match(START))
    for i, row, rule in changes:
        for obj in methods:
            obj.replace(i, row)
        reference.replace(i, row)
        truth = reference.match(rule)
        require(all(truth == obj.match(rule) for obj in methods))
        exact += len(truth)
    return exact


def cycle(variant, watches, changes):
    obj = variant(watches)
    first = len(obj.match(START))
    n = 0
    for i, row, rule in changes:
        obj.replace(i, row)
        n += len(obj.match(rule))
    return first, n


def follow(variants=LONG_METHODS):
    output = {
        "python": platform.python_version(),
        "updates": HORIZON,
        "clock_ns": ["elapsed", "cpu"],
    }
    for mixed in (False, True):
        watches, changes = stream(mixed)
        counts = replay_changes(watches, changes, variants)
        names = list(variants)
        timings = {method: [] for method in names}
        for j in range(3):
            for method in names:
                gc.collect()
                gc.disable()
                try:
                    (first, n), cost = measure(
                        cycle, variants[method], watches, changes
                    )
                finally:
                    gc.enable()
                require(n == counts)
                timings[method].append(cost)
            names = names[1:] + names[:1]
            print("mixed", mixed, j, flush=True)
        output["mixed" if mixed else "rare"] = {
            "first": first,
            "candidates": counts,
            "timings": timings,
        }
    return output


def check_follow(data, variants=LONG_METHODS):
    require(data["clock_ns"] == ["elapsed", "cpu"] and data["updates"] == HORIZON)
    for mode in ("mixed", "rare"):
        report = data[mode]
        require(
            0 < report["first"] < 100000 and 0 < report["candidates"] < HORIZON * 100000
        )
        require(set(report["timings"]) == set(variants))
        for timings in report["timings"].values():
            require(
                len(timings) == 3
                and all(
                    len(pair) == 2 and all(type(x) is int and x > 0 for x in pair)
                    for pair in timings
                )
            )
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--recount", action="store_true")
    cli.add_argument("--edits", action="store_true")
    cli.add_argument("--known", action="store_true")
    args = cli.parse_args()
    if args.edits or args.known:
        path = KNOWN if args.known else LONG
        variants = KNOWN_METHODS if args.known else LONG_METHODS
        if args.measure:
            require(not path.exists())
            report = check_follow(follow(variants), variants)
            with path.open("x") as stream_file:
                stream_file.write(json.dumps(report, separators=(",", ":")) + "\n")
        else:
            report = check_follow(json.loads(path.read_bytes()), variants)
        if args.recount:
            for mode in ("rare", "mixed"):
                require(
                    replay_changes(*stream(mode == "mixed"), variants)
                    == report[mode]["candidates"]
                )
        print(report)
        raise SystemExit(0)
    if args.measure:
        require(not REPORT.exists())
        data = check(run())
        with REPORT.open("x") as file:
            file.write(json.dumps(data, separators=(",", ":")) + "\n")
    else:
        data = check(json.loads(REPORT.read_bytes()))
    if args.recount:
        for size in SIZES:
            watches = group(size)
            for key in GROUPS:
                require(
                    accuracy(watches, key, sequence(key))
                    == data["zones"][str(size)][key]["counts"]
                )
    show(data)

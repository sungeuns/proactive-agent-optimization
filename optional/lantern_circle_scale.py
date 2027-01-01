"""Time crossing lookups at a local host. Use --run to collect new times on stdout."""

import argparse
import csv
import gzip
import hashlib
import json
import platform
import random
import sqlite3
import sys
import tempfile
from bisect import bisect_left
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from statistics import median
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/measured/lantern-circle-scale.json"
PLAN = ROOT / "research/lantern-circle-scale-plan.ko.md"
PIN = "f31ec2aea6bb8c8aed63abbc1a9ecd3c0566945a91266fb0cd8e5a129c0f853e"
ARCHIVE_SHA = "05dc46bf7da6e3bacba66f406a80ad538a7304a38159ec126c29ea78387a3137"
N = 100_000
ROUNDS = 7
MODES = ("scan", "sku", "range", "ram", "band")
INDEXES = {
    "sku": "sku, owner, cap",
    "range": "sku, cap",
    "band": "sku, ((cap+99)/100)*100",
}
BAND_QUERY = """SELECT w.owner,c.new,c.old FROM change AS c
                CROSS JOIN watch AS w INDEXED BY lookup
                WHERE w.sku=c.sku AND ((w.cap+99)/100)*100
                BETWEEN ((c.new+99)/100)*100 AND ((c.old+98)/100)*100"""
JOINS = {
    "scan": "watch AS w NOT INDEXED CROSS JOIN change AS c",
    "sku": "change AS c CROSS JOIN watch AS w INDEXED BY lookup",
    "range": "change AS c CROSS JOIN watch AS w INDEXED BY lookup",
}
PREDICATE = "WHERE w.sku=c.sku AND w.cap>=c.new AND w.cap<c.old"


def encode(x):
    return json.dumps(
        x, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def source_sha():
    return sha(Path(__file__).read_bytes().replace(PIN.encode(), b"<evidence>", 1))


def require(ok):
    if not ok:
        raise ValueError("Invalid local candidate benchmark")


def distribution(path):
    with path.open("rb") as handle:
        for_hash = hashlib.sha256()
        for block in iter(lambda: handle.read(1 << 20), b""):
            for_hash.update(block)
    require(for_hash.hexdigest() == ARCHIVE_SHA)
    seen = set()
    with gzip.open(path, "rt", encoding="utf-8", newline="") as src:
        for row in csv.DictReader(src):
            if row["event_type"] == "view":
                seen.add((int(row["user_id"]), int(row["product_id"])))
                if len(seen) == N:
                    break
    require(len(seen) == N)
    sizes = Counter(product for _, product in seen)
    return [list(pair) for pair in sorted(Counter(sizes.values()).items())]


def registrations(counts):
    require(sum(size * number for size, number in counts) == N)
    products = []
    for size, number in reversed(counts):
        products.extend([size] * number)
    skus = [i for i, size in enumerate(products) for _ in range(size)]
    rng = random.Random(157)
    rng.shuffle(skus)
    return [(i, sku, 9000 + 10 * rng.randrange(100)) for i, sku in enumerate(skus)]


def batches(total):
    cases = {"quiet": []}
    for name, price in (("none", 9999), ("narrow", 9990), ("all", 9000)):
        cases["top_" + name] = [(0, 10000, price)]
        if total > 1:
            cases["catalog_" + name] = [(i, 10000, price) for i in range(total)]
    cases["top_middle"] = [(0, 9500, 9490)]
    if total > 1:
        cases["top100"] = [(i, 10000, 9990) for i in range(100)]
        sample = random.Random(158).sample(range(total), 16)
        cases["sample16"] = [(i, 10000, 9990) for i in sample]
    return cases


def truth(rows, events):
    prices = {sku: (old, new) for sku, old, new in events}
    require(len(prices) == len(events))
    touched = rough = 0
    matches = []
    for owner, sku, cap in rows:
        if sku in prices:
            touched += 1
            old, new = prices[sku]
            ceiling = (cap + 99) // 100 * 100
            rough += ceiling >= new and ceiling - 99 < old
            if old > cap and new <= cap:
                matches.append(owner)
    return touched, rough, sorted(matches)


def expected(rows, changes):
    answers, stats = {}, {}
    for name, batch in changes.items():
        touched, rough, matches = truth(rows, batch)
        answers[name] = matches
        stats[name] = {
            "products": len(batch),
            "touched": touched,
            "band_returns": rough,
            "returned": len(matches),
            "output_sha256": sha(encode(matches)),
        }
    return answers, stats


class Host:
    def __init__(self, db, rows, mode):
        self.db = db
        self.ram = None
        self.private = None
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute(
            "CREATE TABLE watch(owner INTEGER PRIMARY KEY,sku INTEGER,cap INTEGER)"
        )
        db.executemany("INSERT INTO watch VALUES (?,?,?)", rows)
        if mode in INDEXES:
            db.execute(f"CREATE INDEX lookup ON watch ({INDEXES[mode]})")
        db.commit()
        if mode == "ram":
            self.ram = defaultdict(list)
            for sku, cap, owner in db.execute("SELECT sku,cap,owner FROM watch"):
                self.ram[sku].append((cap, owner))
            for bucket in self.ram.values():
                bucket.sort()
        else:
            db.execute(
                "CREATE TEMP TABLE change(sku INTEGER PRIMARY KEY,old INTEGER,new INTEGER)"
            )
            if mode == "band":
                self.query = BAND_QUERY
                self.private = dict(db.execute("SELECT owner,cap FROM watch"))
            else:
                self.query = f"SELECT w.owner FROM {JOINS[mode]} {PREDICATE}"

    def route(self, events):
        if not events:
            return []
        if self.ram is not None:
            ids = []
            for sku, old, new in events:
                index = self.ram.get(sku, ())
                start = bisect_left(index, (new,))
                end = bisect_left(index, (old,))
                ids.extend(owner for cap, owner in index[start:end])
            return ids
        with self.db:
            self.db.execute("DELETE FROM change")
            self.db.executemany("INSERT INTO change VALUES (?,?,?)", events)
            if self.private is not None:
                return [
                    owner
                    for owner, new, old in self.db.execute(self.query)
                    if new <= self.private[owner] < old
                ]
            return [owner for (owner,) in self.db.execute(self.query)]


def repetitions(mode, stats):
    if not stats["products"]:
        return 10_000
    if mode == "scan" or stats["products"] > 100 or stats["returned"] >= 10000:
        return 1
    return 101 if stats["returned"] < 100 else 11


def trial(rows, changes, answers, stats, mode, order):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "store.sqlite"
        begin = perf_counter_ns()
        with closing(sqlite3.connect(path)) as db:
            host = Host(db, rows, mode)
            load_ns = perf_counter_ns() - begin
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            page_size = db.execute("PRAGMA page_size").fetchone()[0]
            out = {"load_ns": load_ns, "db_bytes": pages * page_size, "batch_ns": {}}
            for name in order:
                batch = changes[name]
                correct = answers[name]
                require(sorted(host.route(batch)) == correct)
                repeats = repetitions(mode, stats[name])
                # Check *each* materialized output, outside the timed region.
                total = 0
                for _ in range(repeats):
                    start = perf_counter_ns()
                    result = host.route(batch)
                    total += perf_counter_ns() - start
                    require(sorted(result) == correct)
                    del result
                out["batch_ns"][name] = total
            return out


def summarize(stats, trials):
    summary = {}
    require(set(trials) == set(MODES))
    for mode, series in trials.items():
        require(len(series) == ROUNDS)
        for item in series:
            require(set(item) == {"load_ns", "db_bytes", "batch_ns"})
            require(set(item["batch_ns"]) == set(stats))
            nums = [item["load_ns"], item["db_bytes"], *item["batch_ns"].values()]
            require(all(type(n) is int and n > 0 for n in nums))
        summary[mode] = {
            "load_ns": median(item["load_ns"] for item in series),
            "db_bytes": median(item["db_bytes"] for item in series),
            "batch_ns": {
                k: round(
                    median(t["batch_ns"][k] for t in series) / repetitions(mode, val)
                )
                for k, val in stats.items()
            },
            "iterations": {k: repetitions(mode, val) for k, val in stats.items()},
        }
    return summary


def replay(counts, observed=None):
    studies = {}
    for group, freq in (("sample", counts), ("concentrated", [[N, 1]])):
        rows = registrations(freq)
        changes = batches(sum(n for _, n in freq))
        answers, stats = expected(rows, changes)
        if observed is None:
            trials = {mode: [] for mode in MODES}
            rng = random.Random(159)
            for r in range(ROUNDS):
                offset = r % len(MODES)
                for mode in MODES[offset:] + MODES[:offset]:
                    order = list(changes)
                    rng.shuffle(order)
                    trials[mode].append(
                        trial(rows, changes, answers, stats, mode, order)
                    )
        else:
            trials = observed[group]["trials"]
        studies[group] = {
            "inputs_sha256": sha(encode([rows, changes])),
            "counts": stats,
            "trials": trials,
            "median": summarize(stats, trials),
        }
    return studies


def measure(counts):
    return {
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "plan_sha256": sha(PLAN.read_bytes()),
        "runner_sha256": source_sha(),
        "archive_sha256": ARCHIVE_SHA,
        "counts": counts,
        "groups": replay(counts),
    }


def verify(record):
    require(sha(encode(record)) == PIN)
    require(record["plan_sha256"] == sha(PLAN.read_bytes()))
    require(record["runner_sha256"] == source_sha())
    require(record["archive_sha256"] == ARCHIVE_SHA)
    require(
        encode(record["groups"]) == encode(replay(record["counts"], record["groups"]))
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run",
        action="store_true",
        help="time new trials without replacing the saved evidence",
    )
    parser.add_argument(
        "--archive", type=Path, help="rederive counts from 2019-Nov.csv.gz"
    )
    opts = parser.parse_args()
    if opts.archive:
        counts = distribution(opts.archive)
    if not opts.run or not opts.archive:
        doc = json.loads(REPORT.read_bytes())
        verify(doc)
        if opts.archive:
            require(counts == doc["counts"])
        counts = doc["counts"]
    if opts.run:
        sys.stdout.buffer.write(encode(measure(counts)) + b"\n")
    else:
        print(
            f"Verified {len(MODES)} local routing methods, {N:,} watches, {ROUNDS} rounds"
        )


if __name__ == "__main__":
    main()

"""Validate single-topic burst thresholds against first-view price state changes."""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

from . import lantern_persist_burst as burst
from . import lantern_persist_history as h

f = h.f
OUT = h.OUT.with_name("lantern-persist-volume.json")
PIN = "8a49859c621cd816dae4b15bba671135acb98d4d65a9882c331bece80fe44a3b"
CUTS = (1, 2, 8, 30, 313)
SCOPES = {k: h.SCENARIOS[k] for k in ("30s", "144m")}
SAMPLES = ("states", "known", *SCOPES)
FIELDS = ("total", "maximum", *(str(c) for c in CUTS))


def require(ok):
    if not ok:
        raise ValueError("Inconsistent observed burst frequencies")


def counts(user, changes, initial, stop):
    """Measure one peak per interest. Count arrivals only in gaps ending before stop."""
    known = 0
    last = initial
    for _, price, _ in changes:
        if price and price != last:
            known += 1
            last = price
    result = {"states": len(changes), "known": known}
    for name, (period, utc) in SCOPES.items():
        origin = h.phase(user, period, utc)
        backlog = Counter()
        for t, _, _ in changes:
            due = t + 5
            reconnect = h.resume(due, period, origin)
            if due < reconnect < stop:
                backlog[reconnect] += 1
        result[name] = max(backlog.values(), default=0)
    return result


def add(result, n):
    result["total"] += n
    result["maximum"] = max(n, result["maximum"])
    for cut in CUTS:
        result[str(cut)] += n >= cut


class Replay(h.Replay):
    def __init__(self):
        super().__init__()
        self.volume = {k: Counter(dict.fromkeys(FIELDS, 0)) for k in SAMPLES}
        self.sends = 0

    def watch(self, user, changes, start, stop, price, times):
        super().watch(user, changes, start, stop, price, times)
        for name, n in counts(user, changes, price, stop).items():
            add(self.volume[name], n)
        self.sends += f.evaluate(
            changes, start, stop, 95 * price // 100, *f.ARMS["hint5"]
        )[3]


def replay(job):
    # Reuse all exclusions, idle watches and coverage, skipping policy simulation.
    with patch.object(h, "SCENARIOS", {}):
        r = Replay()
        with patch.object(f, "product", r.product):
            key, original = f.replay(job)
        c = r.data["coverage"]
        c["rows"] = original["coverage"]["rows"]
        return key, {"coverage": c, "volume": r.volume, "sends": r.sends}


def collect(root):
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, key) for key in h.MONTHS]))
    return {"source": h.PIN, "parts": parts}


def verify_breakpoints():
    data = json.loads(burst.REPORT.read_bytes())
    burst.verify(data)
    per = {r["updates"]: r["per_reader"] for r in data["summary"]}
    for cut, factor in ((30, 10), (313, 100)):
        require(per[cut - 1]["resume"] < factor * per[cut - 1]["reset"])
        require(per[cut]["resume"] >= factor * per[cut]["reset"])


def verify(doc):
    verify_breakpoints()
    require(set(doc) == {"source", "parts"} and doc["source"] == h.PIN)
    require(set(doc["parts"]) == set(h.MONTHS))
    baseline = h.load()["parts"]
    ref = f.load()["parts"]
    for month, part in doc["parts"].items():
        require(set(part) == {"coverage", "volume", "sends"})
        c = part["coverage"]
        require(
            c == baseline[month]["coverage"] and all(type(v) is int for v in c.values())
        )
        v = part["volume"]
        require(set(v) == set(SAMPLES))
        require(v["states"]["1"] == c["change"])
        require(part["sends"] == ref[month]["hint5"]["sends"] <= v["states"]["total"])
        for name, row in v.items():
            require(set(row) == set(FIELDS))
            require(all(type(n) is int and n >= 0 for n in row.values()))
            require(all(row[k] <= v["states"][k] for k in FIELDS))
            require(row["maximum"] <= row["total"] <= row["maximum"] * row["1"])
            require(row["1"] <= c["watches"])
            if row["maximum"] <= 2:
                require(row["total"] == row["1"] + row["2"])
            if name in SCOPES:
                require(row["maximum"] <= SCOPES[name][0] // 10)
            last = c["watches"]
            for n in CUTS:
                number = row[str(n)]
                require((row["maximum"] >= n) == bool(number))
                require(number <= last and n * number <= row["total"])
                last = number
    return doc


def combine(doc, months=h.MONTHS):
    result = {}
    for name in SAMPLES:
        rows = [doc["parts"][k]["volume"][name] for k in months]
        result[name] = {
            k: (max if k == "maximum" else sum)(r[k] for r in rows) for k in FIELDS
        }
    return result


def load():
    require(f.history.digest(OUT) == PIN)
    doc = verify(json.loads(OUT.read_bytes()))
    require(f.raw(doc) == OUT.read_bytes())
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    args = parser.parse_args()
    doc = load()
    if args.archives:
        require(f.raw(verify(collect(args.archives))) == OUT.read_bytes())
    print("watches", sum(p["coverage"]["watches"] for p in doc["parts"].values()))
    for name, row in combine(doc).items():
        print(name, row)


if __name__ == "__main__":
    main()

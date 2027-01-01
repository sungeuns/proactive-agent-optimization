"""Re-score concurrent uploads and modeled delayed backup from MONROE aggregates."""

import argparse
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from itertools import permutations
from pathlib import Path

from tools.sale_times import unique

from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-network.json"
RAW = ROOT / "artifacts/catch-monroe.csv"
PLAN = ROOT / "research/catch-network-plan.ko.md"
PLAN_SHA = "dc770c9b2f4883006238618b087bc9214e6ea9ed784601a430c6f7a9d151e86f"
RAW_SHA = "53de14e2316b743e83d9c73dd35a554671b4afa2b9ff932058d380664cec8317"
RAW_MD5 = "d56741be8cdd8066f3be9bfad421b7a4"
PIN = "f678db4aa70e7667f6c3c93d4ef1b24a32772664878ac10648fe88a0052e63bb"
PROTOCOLS = ("HTTPS", "TCP", "UDP")
DEADLINES = (200, 1000)
OPS = ("op0", "op1", "op2")
ARMS = {"single": 4, "dual": 0, "quarter": 1, "half": 2, "three_quarters": 3}
PAIRS = tuple(permutations(range(3), 2))


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    token = f'PIN = "{PIN}"'.encode()
    need(code.count(token) == 1)
    return {
        "source": "https://zenodo.org/records/1287752",
        "authors": "Fehmi Ben Abdesslem, Henrik Abrahamsson, Bengt Ahlgren",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "changes": "Grouped concurrent uploads, binned measured times and modeled delayed starts.",
        "raw": RAW_SHA,
        "md5": RAW_MD5,
        "plan": PLAN_SHA,
        "analysis": digest(code.replace(token, b'PIN = ""')),
    }


def sample(row):
    if row["Status"] != "5685":
        return None
    if not row["TransactionTime"]:
        return None
    ms = Decimal(row["TransactionTime"]) * 1000
    need(ms.is_finite() and ms > 0)
    return ms


def triples(rows):
    """Do not rely on row order, transaction numbers or recorded best times."""
    runs = defaultdict(list)
    for r in rows:
        need(r["protocol"] in PROTOCOLS)
        runs[r["experiment"], r["protocol"]].append(r)
    for (_, protocol), group in runs.items():
        group.sort(key=lambda r: datetime.fromisoformat(r["Timestamp"]))
        need(len(group) % 3 == 0)
        for i in range(0, len(group), 3):
            batch = group[i : i + 3]
            offsets = {Decimal(r["diff"]) for r in batch}
            span = datetime.fromisoformat(
                batch[-1]["Timestamp"]
            ) - datetime.fromisoformat(batch[0]["Timestamp"])
            need(span.days == span.seconds == 0 and span.microseconds <= 10000)
            need(offsets == {Decimal(span.microseconds) / 1000})
            by_op = {r["Interface"]: r for r in batch}
            need(set(by_op) == set(OPS))
            missing = sum(
                r["Status"] == "5685" and not r["TransactionTime"] for r in batch
            )
            yield protocol, missing, tuple(sample(by_op[op]) for op in OPS)


def bins(times, deadline):
    """1–4 are right-inclusive quarters. 5 lacks proof by this deadline."""

    def digit(t):
        if t is not None:
            for k in range(1, 5):
                if 4 * t <= deadline * k:
                    return str(k)
        return "5"

    return "".join(map(digit, times))


def score(histogram, pairs=PAIRS):
    # With inclusive cutoffs, the quarter bins contain sufficient statistics.
    n = sum(histogram.values()) * len(pairs)
    results = {}
    for name, wait in ARMS.items():
        backups = recovered = misses = 0
        for code, count in histogram.items():
            point = tuple(map(int, code))
            for a, b in pairs:
                sent = wait < 4 and point[a] > wait
                saved = point[a] == 5 and sent and point[b] <= 4 - wait
                backups += count * sent
                recovered += count * saved
                misses += count * (point[a] == 5 and not saved)
        results[name] = {
            "backup": backups,
            "recovered": recovered,
            "misses": misses,
            "on_time": n - misses,
        }
    gain = results["dual"]["recovered"]
    passed = {
        str(k): [
            name
            for name, item in results.items()
            if gain > 0
            and 20 * item["recovered"] >= 19 * gain
            and k * item["backup"] <= n
        ]
        for k in (10, 100)
    }
    return {"primary": n, "passed": passed, **results}


def summary(histogram):
    return {
        "bins": dict(histogram),
        "pooled": score(histogram),
        "ordered": {f"{OPS[a]}_{OPS[b]}": score(histogram, [(a, b)]) for a, b in PAIRS},
    }


def panel(samples):
    rows = len(samples)
    incomplete = sum(bool(m) for m, _ in samples)
    data = {
        "scheduled": 7200,
        "triples": rows,
        "unobserved": 7200 - rows,
        "missing_times": sum(m for m, _ in samples),
        "missing_triples": incomplete,
    }
    for deadline in DEADLINES:
        data[str(deadline)] = {
            label: summary(
                Counter(
                    bins(point, deadline) for m, point in samples if not drop or not m
                )
            )
            for label, drop in (("all", False), ("timed", True))
        }
    return data


def collect():
    raw = RAW.read_bytes()
    need(len(raw) == 13882992 and digest(raw) == RAW_SHA)
    need(hashlib.md5(raw, usedforsecurity=False).hexdigest() == RAW_MD5)
    rows = list(csv.DictReader(io.StringIO(raw.decode("ascii"))))
    need(len(rows) == 44844 and len({r["experiment"] for r in rows}) == 60)
    parts = defaultdict(list)
    for protocol, missing, times in triples(rows):
        parts[protocol].append((missing, times))
    doc = {"sources": sources(), "panels": {p: panel(parts[p]) for p in PROTOCOLS}}
    check(doc)
    return doc


def check(doc):
    exact(doc["sources"], sources())
    exact(sorted(doc["panels"]), sorted(PROTOCOLS))
    for p, count in zip(PROTOCOLS, (5129, 5003, 4816), strict=True):
        data = doc["panels"][p]
        exact(
            [data["scheduled"], data["triples"], data["unobserved"]],
            [7200, count, 7200 - count],
        )
        incomplete = data["missing_triples"]
        exact(data["missing_times"], 17 if p == "TCP" else 0)
        need(0 <= incomplete <= data["missing_times"] <= 3 * incomplete)
        for d in DEADLINES:
            arms = data[str(d)]
            for label, n in (("all", count), ("timed", count - incomplete)):
                hist = arms[label]["bins"]
                need(all(len(key) == 3 and set(key) <= set("12345") for key in hist))
                need(all(type(x) is int and x > 0 for x in hist.values()))
                exact(sum(hist.values()), n)
                exact(arms[label], summary(hist))
            need(Counter(arms["timed"]["bins"]) <= Counter(arms["all"]["bins"]))
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    run = cli.parse_args()
    doc = read()
    if run.replay:
        exact(collect(), doc)
    for protocol, cohort in doc["panels"].items():
        for deadline in DEADLINES:
            print(protocol, deadline, cohort[str(deadline)]["all"]["pooled"])

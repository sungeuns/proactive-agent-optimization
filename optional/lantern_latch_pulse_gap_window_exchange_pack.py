"""Measure a reversible local representation. No transport or device access."""

import argparse
import json
import random
import statistics
import subprocess
import tempfile
import time

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_exchange as x

NAME = x.STEM + "-pack"
PLAN = x.PLAN.with_name(NAME + "-plan.ko.md")
FILE = x.FILE.with_name(NAME + ".json")
JS = x.EXAMPLE / "experiment.cjs"
PIN = "1c08d32e69b82f21aaeed54b741704d828ba363084a0ea4a68c97467563e55e4"
TRIALS = 7


def irregular(kind):
    rng = random.Random(1204)
    amount = 1500000 if kind == "descent" else 100000
    path = [["A", 0, amount]]
    elapsed = 0
    for i in range(10000):
        elapsed += rng.randint(1, 1000)
        if kind == "descent":
            amount -= rng.randint(1, 100)
        else:
            amount = 100000 + (1 if i % 2 == 0 else -1) * rng.randint(1, 1000)
        path.append(["A", elapsed, amount])
    require(elapsed < x.H)
    at = x.E + elapsed + 300
    return dict(x.synthetic(0, "stairs"), ledger=path, at=at, firm=at + 5000)


def sources():
    return {
        "base": x.PIN,
        "plan": x.digest(PLAN.read_bytes()),
        "experiment": x.digest(JS.read_bytes()),
    }


def check(cases):
    trials = []
    wanted = []
    for c, sku, cap in cases:
        raw = x.original(c)
        watch = x.client(c, raw, sku, cap, start=c["epoch"])
        truth = x.expected(c, x.paths(c)[sku], watch)
        trials.append({"watch": watch, "ledger": c["ledger"]})
        wanted.append(truth)
    output = []
    for raw, ref in zip(x.run(["node", JS], trials), wanted, strict=True):
        doc = json.loads(raw, object_pairs_hook=unique)
        require(x.p.encode(doc["result"]) == x.p.encode(ref))
        require(doc["stored"] <= doc["original"] + 1)
        output.append(doc)
    return output


def timed(binary, c, cap):
    body = x.p.encode(c) + b"\n"
    original = x.original(c)
    watch = x.client(c, original, "A", cap, start=x.E)
    expect = x.expected(c, x.paths(c)["A"], watch)
    # From start of the compiled process through parse of diagnostic result.
    # Include the Python bridge, but exclude construction of test inputs.
    times = []
    for _ in range(TRIALS):
        start = time.perf_counter_ns()
        raw = subprocess.check_output([binary], input=body, timeout=30)
        require(raw == original + b"\n")
        call = dict(watch, packet=raw[:-1].decode())
        result = json.loads(x.run(x.NODE, [call])[0])
        end = time.perf_counter_ns()
        require(x.p.encode(result) == x.p.encode(expect))
        times.append((end - start) // 1000)
    return times


def run(*, clock):
    data = {"inputs": sources(), "cases": {}, "time_us": {}}
    rng = random.Random(204)
    counts = {"packets": 0, "mode": 0, "stored": 0, "original": 0, "history": 0}
    for batch in range(0, 1000, 25):
        cases = []
        for j in range(batch, batch + 25):
            c = x.group_case(j, rng)
            sku = rng.choice(list(x.paths(c)))
            cases.append((c, sku, rng.randint(97, 105)))
        for row in check(cases):
            for key in counts:
                counts[key] += 1 if key == "packets" else row[key]
    data["random"] = counts
    with tempfile.TemporaryDirectory() as tmp:
        binary = x.build(tmp) if clock else None
        for kind in ("stairs", "bounce", "descent", "uneven"):
            cap = {"stairs": 299999, "descent": 1499999}.get(kind, 100000)
            for n in x.STEPS if kind in ("stairs", "bounce") else [10000]:
                c = (
                    x.synthetic(n, kind)
                    if kind in ("stairs", "bounce")
                    else irregular(kind)
                )
                key = f"{kind}-{n}"
                data["cases"][key] = check([(c, "A", cap)])[0]
                if clock and n >= 10000:
                    data["time_us"][key] = timed(binary, c, cap)
    return data


def read():
    x.read()
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(
        x.digest(raw) == PIN and raw == x.canonical(doc) and doc["inputs"] == sources()
    )
    require(
        len(doc["cases"]) == 16
        and len(doc["time_us"]) == 6
        and doc["random"]["packets"] == 1000
    )
    for row in doc["cases"].values():
        require(0 < row["stored"] <= row["original"] + 1 and row["mode"] in (0, 1))
        require(row["history"] > 0 and row["result"]["status"] in ("empty", "pending"))
    for name, samples in doc["time_us"].items():
        require(name in doc["cases"] and len(samples) == TRIALS and min(samples) > 0)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        data = run(clock=True)
        with FILE.open("xb") as out:
            out.write(x.canonical(data))
        print(x.digest(FILE.read_bytes()))
    else:
        data = read()
        if args.replay:
            require(run(clock=False) == dict(data, time_us={}))
    print(data["random"])
    for k, row in data["cases"].items():
        t = data["time_us"].get(k)
        print(
            k,
            row["original"],
            row["history"],
            row["stored"],
            (statistics.median(t), max(t)) if t else "-",
        )

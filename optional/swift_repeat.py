"""Repeat one post-selection timing boundary across all four PHP allocations."""

import argparse
import json

from tools.sale_times import require, unique

from . import swift_check as audit
from . import swift_live as lab

ROTATIONS = tuple(f"swap{i}" for i in range(len(lab.MODES)))
CASES = (*ROTATIONS, "nearby")
SOURCE = "r900"
RESULT = audit.RESULT.with_name("swift-repeat.json")


def path(name):
    require(name in CASES)
    return lab.RAW / ("swift-repeat-" + name + ".json")


def allocation(name):
    require(name in CASES)
    offset = CASES.index(name) % len(lab.MODES)
    return offset, {m: (i + offset) % len(lab.MODES) for i, m in enumerate(lab.MODES)}


def trial(name, servers):
    offset, assigned = allocation(name)
    t = lab.Trial(SOURCE, {m: servers[lab.MODES[idx]] for m, idx in assigned.items()})
    t.name, t.order = name, offset
    if name == "nearby":
        for server in servers.values():
            server.delay_ms = 0
    return t


def record(name):
    return json.loads(path(name).read_bytes(), object_pairs_hook=unique)


def verify(name, row):
    order, assigned = allocation(name)
    for m, idx in assigned.items():
        n = row["lanes"][m]["server"]
        require(type(n) is int and n == idx)
    return audit.verify(
        SOURCE, row, order=order, delay=0 if name == "nearby" else 200
    ) | {"servers": assigned}


def report():
    cases = {}
    last = audit.record("above")["finish"]
    for name in CASES:
        raw = record(name)
        require(raw["epoch"] > last)
        cases[name] = verify(name, raw)
        last = raw["finish"]
    return {
        "cases": cases,
        "delayed_hits": {
            m: sum(cases[k]["methods"][m]["hit"] for k in ROTATIONS) for m in lab.MODES
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    if args.measure:
        lab.collect(CASES, trial, path)
    data = report()
    if args.measure or args.write:
        RESULT.write_text(json.dumps(data, indent=2) + "\n")
    require(data == json.loads(RESULT.read_bytes(), object_pairs_hook=unique))
    print(data["delayed_hits"])

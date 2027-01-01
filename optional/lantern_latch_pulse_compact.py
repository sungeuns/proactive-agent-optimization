"""Real loopback response sizes for fixed-catalog deltas and irregular price moves."""

import argparse
import json
import tempfile
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_wire as wire

from . import lantern_latch_pulse_http as lab

FILE = lab.FILE.with_name("lantern-latch-pulse-compact.json")
PLAN = lab.PLAN.with_name("lantern-latch-pulse-compact-plan.ko.md")
PLAN_SHA = "76f98f7a9fdab93a1d650df09e7ca5607710446bcc832039c986029136a83c35"
PIN = "1ad5e56a8217a2d452dfa90fadb8fc2a4802fecaa5a513ea1b536ddeee9a9b10"
CONTROL = ("current_json", "pulse_json")
COMPACT = "pulse_compact"
KINDS = ("plain", "sparse", "dense")
need = lab.need
fixed = lab.prices


def irregular(size, dense, day):
    """Change the small-unit offset only on days with an existing price edit."""
    need(dense and 1 <= day <= 12)
    values = fixed(size, dense, day)
    for n, sku in enumerate(values):
        path = lab.PATHS[n % len(lab.PATHS)]
        changed = day
        while changed > 1 and path[changed - 1] == path[changed - 2]:
            changed -= 1
        if changed > 1:
            salt = f"{sku}:{changed}".encode()
            offset = int(lab.digest(salt)[:8], 16) % 900
            values[sku] = path[day - 1] * 1000 + offset
    return values


def compact(rows):
    """Verify the reversible whole response against each last observed table."""
    output = []
    counts = {name: Counter(dict.fromkeys(KINDS, 0)) for name in lab.OFFLINE}
    previous = {}
    for day, (board, truth, docs) in enumerate(rows, 1):
        merged = {}
        for name, doc in docs.items():
            if day == 1:
                out = doc
            else:
                out = wire.pack(doc, board)
                if out["v"] == 2:
                    kinds = {step[2] for step in out["steps"]}
                    need(kinds in ({0}, {1}))
                    kind = "dense" if 1 in kinds else "sparse"
                    need(wire.expand(out, previous[name]) == doc)
                else:
                    kind = "plain"
                    need(out == doc)
                counts[name].update([kind])
            previous[name] = board
            merged[name] = out
        output.append((board, truth, merged))
    return output, counts


def experiment(folder, pair, size, dense, jitter):
    manager = patch.object(lab, "prices", irregular) if jitter else nullcontext()
    with manager:
        rows = lab.fixtures(folder, size, dense)
    packed, counts = compact(rows)
    for name in lab.OFFLINE:
        arms = {mode: lab.observe(rows, pair, folder, name, mode) for mode in CONTROL}
        arms[COMPACT] = lab.observe(packed, pair, folder, name, COMPACT)
        yield {
            "size": size,
            "dense": dense,
            "irregular": jitter,
            "schedule": name,
            "choices": dict(counts[name]),
            "arms": arms,
        }


def settings():
    for size in lab.SIZES:
        for dense in (False, True):
            yield size, dense, False
    yield 1000, True, True


def measure():
    need(lab.digest(PLAN.read_bytes()) == PLAN_SHA)
    cases = []
    with lab.loopback() as pair:
        for size, dense, jitter in settings():
            with tempfile.TemporaryDirectory() as temp:
                cases.extend(experiment(Path(temp), pair, size, dense, jitter))
    report = {"plan": PLAN_SHA, "http": lab.PIN, "cases": cases}
    validate(report)
    return report


def consistent(data, reference):
    for phase in ("init", "updates", "total"):
        record = data[phase]
        need(set(record) == set(reference[phase]))
        need(all(type(n) is int and n >= 0 for n in record.values()))
        for key in ("requests", "request_bytes", "cached"):
            need(record[key] == reference[phase][key])
        need(
            record["total_bytes"]
            == record["request_bytes"]
            + record["response_headers"]
            + record["gzip_bytes"]
        )
        need(record["response_headers"] > 0 and record["gzip_bytes"] > 0)
    for key, value in data["total"].items():
        need(data["init"][key] + data["updates"][key] == value)
    need(data["scores"] == reference["scores"] and data["init"] == reference["init"])


def validate(doc):
    need(doc["plan"] == PLAN_SHA == lab.digest(PLAN.read_bytes()))
    need(doc["http"] == lab.PIN)
    refs = {
        (x["size"], x["dense"], x["schedule"]): x["arms"] for x in lab.read()["cases"]
    }
    expected = [(*cfg, name) for cfg in settings() for name in lab.OFFLINE]
    for row, (size, dense, jitter, name) in zip(doc["cases"], expected, strict=True):
        need(
            row["size"] == size
            and row["dense"] is dense
            and row["irregular"] is jitter
            and row["schedule"] == name
        )
        ref = refs[size, dense, name]
        arms = row["arms"]
        need(set(arms) == {*CONTROL, COMPACT})
        for mode in CONTROL:
            consistent(arms[mode], ref[mode])
            if not jitter:
                need(arms[mode] == ref[mode])
        new = arms[COMPACT]
        old = arms["pulse_json"]
        consistent(new, old)
        need(new["updates"]["gzip_bytes"] <= old["updates"]["gzip_bytes"])
        choices = row["choices"]
        need(set(choices) == set(KINDS))
        need(all(type(n) is int and n >= 0 for n in choices.values()))
        need(sum(choices.values()) == new["updates"]["requests"])


def read():
    raw = FILE.read_bytes()
    need(lab.digest(raw) == PIN)
    doc = json.loads(raw)
    need(raw == lab.p.encode(doc) + b"\n")
    validate(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        need(saved == measure())
    for case in saved["cases"]:
        if case["size"] == 1000:
            print(
                case["dense"],
                case["irregular"],
                case["schedule"],
                case["choices"],
                {
                    mode: data["total"]["total_bytes"]
                    for mode, data in case["arms"].items()
                },
            )

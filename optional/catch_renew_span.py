"""Additional synthetic stress study after the two-zone experiment."""

import argparse
import gzip
import json
import random

from tools import offerwatch_renew_postage as postage

from . import catch_renew_landed as lab

p, need = postage.p, postage.need
KEY = ["shop-kr", "WX-101", "63122"]
PLAN = lab.ROOT / "research/catch-renew-span-plan.ko.md"
OUT = lab.OUT.with_name("catch-renew-span.json")
PIN = "39499dbce1aff67613b0184e07413b47e021e9f18801eb5b59c7c6541e78c0ef"
STEP = OUT.with_name("catch-renew-span-step.json")
STEP_PIN = "ae658cc9ba1b91a1be9e2dfa4dc12428ac219385c5d8b9e4815011613c07a25f"
NAMES = ("flat", "offset", "brief", "variable", "rise", "fall")
SIZES = (52, 168, 1440, 10080)
METHODS = ("all", "runs", "delta", "peaks", "lean", "binary")


def trace(n, k, seed):
    rng = random.Random(271000 + seed)
    now = 1798500000000
    expiry = now + (n + 1) * 60000
    offset = rng.randrange(1, n - 1)
    for i in range(n):
        price, fee, ok = 95000 + seed, 4000, True
        if k == "offset":
            step = rng.randrange(-3999, 4001)
            price += step
            fee -= step
        if k == "brief" and i == offset:
            fee += 1001
        if k == "variable":
            price += rng.randrange(-5000, 5001)
            fee += rng.randrange(-4000, 4001)
            ok = rng.randrange(8) != 0 or i == n - 1
        if k == "rise":
            price += i
        if k == "fall":
            price -= i
        yield [i + 1, now + i * 60000, price, fee, ok, expiry]


def compact(rows):
    runs = []
    for r in reversed(rows):
        if not runs or sum(r[2:]) != sum(runs[-1][2:]):
            runs.append(r)
    return runs[::-1]


def varint(x):
    u = 2 * abs(x) - int(x < 0)
    while u >= 128:
        yield (u & 127) | 128
        u >>= 7
    yield u


def binary(rows, doc):
    # Same envelope, then signed delta triplets to end of body.
    prev = [0, 0, 0]
    data = bytearray((p.pack(dict(doc, past=[1798500000000, 60000])) + "\n").encode())
    for rev, _, u, f in rows:
        next_row = [rev, u, f]
        for x, y in zip(next_row, prev, strict=True):
            data.extend(varint(x - y))
        prev = next_row
    return bytes(data)


def wire(b):
    return min(len(b), len(gzip.compress(b, compresslevel=6, mtime=0)))


def compare(raw):
    lean = postage.lean(KEY, raw)
    joint = p.publish(KEY, raw)
    p.validate_packet(lean)
    price = sum(raw[-1][2:4])
    full = [r[:4] for r in raw[:-1] if r[4]]
    runs = compact(full)
    truth = got = run = price
    a = len(lean["past"])
    b = len(runs)
    for rev, _, u, f, ok, _ in reversed(raw[:-1]):
        if ok:
            truth = max(truth, u + f)
        if a and lean["past"][a - 1][0] == rev:
            a -= 1
            got = sum(lean["past"][a][2:])
        if b and runs[b - 1][0] == rev:
            b -= 1
            run = max(run, sum(runs[b][2:]))
        need(truth == got == run)
        if rev in (1, len(raw) // 2, len(raw) - 1):
            for cap in (price - 1, price, truth - 1, truth):
                need(
                    p.candidate(lean, KEY, rev, cap, raw[-1][1], True)
                    == (price <= cap < truth)
                )
    need(a == b == 0)

    def size(rows):
        return wire(p.pack(dict(joint, past=rows)).encode())

    return [
        size(full),
        size(runs),
        wire(binary(runs, joint)),
        size(joint["past"]),
        size(lean["past"]),
        wire(binary(lean["past"], joint)),
    ]


def replay():
    result = {}
    for n in SIZES:
        result[str(n)] = {}
        for k in NAMES:
            tests = [compare(list(trace(n, k, s))) for s in range(24)]
            result[str(n)][k] = dict(
                zip(METHODS, map(sum, zip(*tests, strict=True)), strict=True)
            )
    return {
        "cases": len(NAMES) * len(SIZES) * 24,
        "anchors": sum(n - 1 for n in SIZES) * len(NAMES) * 24,
        "plan": lab.sha(PLAN.read_bytes()),
        "results": result,
    }


def steps():
    result = {}
    for n in SIZES:
        result[str(n)] = {}
        for k in NAMES:
            total = 0
            for i in range(24):
                doc = postage.lean(KEY, list(trace(n, k, i)))
                packet = postage.compact(doc)
                need(postage.expand(packet) == doc)
                total += wire(p.pack(packet).encode())
            result[str(n)][k] = total
    return result


def checked_steps():
    raw = STEP.read_bytes()
    need(lab.sha(raw) == STEP_PIN)
    return json.loads(raw)


def verified():
    raw = OUT.read_bytes()
    need(lab.sha(raw) == PIN)
    data = json.loads(raw)
    need(data["plan"] == lab.sha(PLAN.read_bytes()))
    need(data["cases"] == 576 and data["anchors"] == sum(n - 1 for n in SIZES) * 144)
    for n in SIZES:
        for name in NAMES:
            row = data["results"][str(n)][name]
            need(
                list(row) == list(METHODS)
                and all(type(x) is int and x > 0 for x in row.values())
            )
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--replay", action="store_true")
    d = verified()
    posthoc = checked_steps()
    if cli.parse_args().replay:
        need(d == replay() and posthoc == steps())
    print(d["cases"], d["anchors"], d["results"]["10080"])

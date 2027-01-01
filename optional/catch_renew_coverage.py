"""Private all-zone Clerk replay and a reproducible delivered-price stress test."""

import gzip
import itertools
import json
import random
import sys
import tempfile
import zlib
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_clerk as clerk
from optional import catch_renew_span as span
from tools import offerwatch_renew_coverage as cover

watch, p, need = cover.watch, cover.p, cover.need
postage = watch.postage
OUT = clerk.OUT.with_name("catch-renew-coverage.json")
PIN = "149df2581e0072377ac90bed0e82f7078ac9783d078c5e83dc685250bf27fcd9"
ROOT = clerk.ROOT
PATTERNS = (*span.NAMES, "walk", "stairs", "split_fall", "noisy_fall")
SIZES = (168, 1440, 10080)
SEEDS = 8
BUDGET = 100000


def inputs():
    names = [
        "research/catch-renew-coverage-plan.ko.md",
        "tools/offerwatch_renew_coverage.py",
        "tools/offerwatch_renew_pocket.py",
        "tools/offerwatch_renew_postage.py",
        "tools/offerwatch_renew_landed.py",
        "optional/catch_renew_clerk.py",
        "optional/catch_renew_span.py",
    ]
    return {name: clerk.digest((ROOT / name).read_bytes()) for name in names} | {
        "clerk": clerk.PIN
    }


def cost(data):
    raw = data.encode("ascii") if type(data) is str else data
    return [1, len(raw), len(gzip.compress(raw, compresslevel=6, mtime=0))]


def plus(*entries):
    return [sum(group) for group in zip(*entries, strict=True)]


def add(table, items):
    for key, value in items.items():
        table[key] = plus(table.get(key, [0, 0, 0]), value)


def csv(groups):
    lines = [postage.HEADER]
    for scope, rows in groups:
        lines.extend(
            ",".join(map(str, [*scope, r, t, u, f, int(ok), end]))
            for r, t, u, f, ok, end in rows
        )
    return "\n".join(lines) + "\n"


def truth(rows, anchor, cap):
    now = rows[-1]
    if not now[4] or now[2] + now[3] > cap or anchor == now[0]:
        return "skip"
    past = [x for x in rows[:-1] if x[0] >= anchor]
    if any(r[4] and r[2] + r[3] > cap for r in past):
        return "ask"
    return "incomplete" if len(past) < now[0] - anchor else "skip"


def enumerate_short():
    # Known low, equal, high, confirmed unavailable, or no observation.
    counts = {"ask": 0, "skip": 0, "incomplete": 0}
    options = [(9, True), (10, True), (11, True), (12, False), None]
    for values in itertools.product(options, repeat=4):
        for available in (False, True):
            rows = [
                [i, 1000 + i, u, 0, ok, 20000]
                for i, pair in enumerate(values, 1)
                if pair
                for u, ok in [pair]
            ]
            rows.append([5, 1005, 10, 0, available, 20000])
            packet = cover.publish([(span.KEY, rows, 1, 5)])
            panel = cover.decode(packet)[tuple(span.KEY)]
            small = cover.decode(
                cover.publish([(span.KEY, rows, 1, 5)], blocked_positions=False)
            )[tuple(span.KEY)]
            need(
                small.blocked is None
                and small.blocked_count == panel.blocked.bit_count()
            )
            for anchor in range(1, 5):
                for cap in (9, 10, 11, 12):
                    result = cover.decide(panel, anchor, cap, 1010)
                    need(result == cover.decide(small, anchor, cap, 1010))
                    target = truth(rows, anchor, cap)
                    need(result["status"] == target)
                    if target == "incomplete":
                        holes = [i for i in range(anchor, 5) if values[i - 1] is None]
                        need(
                            result["next"] == holes[0]
                            and result["missing"] == len(holes)
                        )
                    counts[target] += 1
    return counts


def prices():
    doc = clerk.read()
    clerk.audit(doc)
    data = doc["raw"]
    series = [watch.parse(data["csv"][zone]) for zone in clerk.ZONES]
    return series, data["frames"]


def payloads(groups):
    panels = [(key, rows, 1, rows[-1][0]) for key, rows in groups]
    full = csv(groups)
    lean = [postage.compact(postage.lean(key, rows)) for key, rows in groups]
    packed = p.pack(lean[0] if len(groups) == 1 else lean)
    return {
        "csv": cost(full),
        "trusted_step": cost(packed),
        "coverage": cost(cover.publish(panels)),
        "count": cost(cover.publish(panels, blocked_positions=False)),
    }


def prior(path, scope, docs, method):
    all_rows = csv([(scope, docs)])
    if method == "csv":
        return watch.sync(path, all_rows), False
    if method == "paired":
        subset = [r for r in docs[:-1] if r[4]] + [docs[-1]]
        return watch.sync(path, csv([(scope, subset)])), False
    lean = postage.compact(postage.lean(scope, docs))
    result = watch.sync(path, p.pack(lean))
    retry = result["status"] == "incomplete"
    return (watch.sync(path, all_rows) if retry else result), retry


def replay_clerk():
    groups, frames = prices()

    # Both zones are available before a simulated download. Retain each
    # archived cart result and its original elapsed time after client read.
    def at(b):
        return max(rows[b - 1][1] for _, rows in groups) + 10

    items = []
    pairs = []
    controls = []
    individual = {}
    shared = {}
    with tempfile.TemporaryDirectory() as folder, patch.object(watch, "now") as now:
        home = Path(folder).resolve()
        for j, (scope, source) in enumerate(groups):
            for a, b in ((1, 4), (4, 7), (7, 9), (9, 12), (8, 9)):
                now.return_value = at(a)
                pair = {"zone": j, "first": a, "last": b}
                for method in ("paired", "coverage"):
                    db = home / f"{method}-{j}-{a}"
                    watch.start(db, csv([(scope, [source[a - 1]])]), BUDGET, True)
                    now.return_value = at(b)
                    if method == "paired":
                        result, _ = prior(db, scope, source[a - 1 : b], method)
                    else:
                        packet = cover.publish(
                            [(k, rows[:b], 1, b) for k, rows in groups]
                        )
                        result = cover.sync(db, packet, b)
                    pair[method] = result["status"]
                    now.return_value = at(a)
                carts = [f["zones"][j]["guest"]["cart"] for f in frames[a - 1 : b]]
                target = (
                    any(x[0] == 201 and x[3] > BUDGET for x in carts[:-1])
                    and carts[-1][0] == 201
                    and carts[-1][3] <= BUDGET
                )
                need(pair["coverage"] == ("ask" if target else "skip"))
                pairs.append(pair)
            dbs = {
                m: home / f"{m}-{j}.db" for m in ("csv", "retry", "coverage", "count")
            }
            now.return_value = source[0][1] + 10
            for path in dbs.values():
                watch.start(path, csv([(scope, [source[0]])]), BUDGET, True)
            for b in (4, 7, 9, 12):
                docs = source[:b]
                all_groups = [(k, rows[:b]) for k, rows in groups]
                panels = [(k, rows, 1, b) for k, rows in all_groups]
                guest = frames[b - 1]["zones"][j]["guest"]
                target = frames[b - 1]["zones"][j]["sync"]
                fallback = False
                for m, path in dbs.items():
                    now.return_value = at(b)
                    if m in ("coverage", "count"):
                        packet = cover.publish(
                            panels, blocked_positions=m == "coverage"
                        )
                        req = cover.sync(path, packet, b)
                    else:
                        req, again = prior(path, scope, docs, m)
                        fallback |= again
                    need(req["status"] == target)
                    if target == "ask":
                        now.return_value = (
                            at(b)
                            + guest["finish"]
                            - frames[b - 1]["zones"][j]["client_at"]
                        )
                        status, u, f, total = guest["cart"]
                        ready = watch.confirm(
                            path,
                            {
                                "ticket": req["ticket"],
                                "scope": scope,
                                "revision": b,
                                "checked": now.return_value,
                                "until": docs[-1][5],
                                "unit": u,
                                "fee": f,
                                "available": status == 201,
                            },
                        )
                        need(ready["status"] == "ready" and ready["total"] == total)
                        need(
                            watch.take(path) == ready
                            and watch.take(path) == watch.EMPTY
                        )
                        if m in ("coverage", "count"):
                            need(cover.sync(path, packet, b) == {"status": "skip"})
                    else:
                        need(watch.inbox(path) == watch.EMPTY)
                items.append([j, b, target, fallback])
                for table, material in (
                    (individual, [(scope, docs)]),
                    (shared, all_groups),
                ):
                    fees = payloads(material)
                    fees["retry"] = plus(
                        fees["trusted_step"], fees["csv"] if fallback else [0, 0, 0]
                    )
                    add(table, fees)
            for tag, a, b, omit in (
                ("unknown_holds", 4, 7, (5, 6)),
                ("unknown_high", 1, 4, (3,)),
                ("other_missing", 1, 4, (2,)),
            ):
                rows = [r for r in source[:b] if r[0] not in omit]
                packet = cover.publish([(scope, rows, 1, b)])
                panel = cover.decode(packet)[tuple(scope)]
                result = cover.decide(panel, a, BUDGET, panel.now[1] + 10)
                need(result["status"] == truth(rows, a, BUDGET))
                controls.append([j, tag, result])
        # A seller that silently renumbers a missing observation can hide a high.
        scope, source = groups[0]
        path = home / "renumber"
        now.return_value = source[0][1] + 10
        watch.start(path, csv([(scope, source[:1])]), BUDGET, True)
        now.return_value = source[3][1] + 10
        shortened = source[:2] + [[3, *source[3][1:]]]
        packet = cover.publish([(scope, shortened, 1, 3)])
        renumber = [
            cover.sync(path, packet, 4)["status"],
            cover.sync(path, packet, 3)["status"],
        ]
        need(renumber == ["hold", "skip"])
    return {
        "rows": sum(len(rows) for _, rows in groups),
        "paired": pairs,
        "sync": items,
        "single_cost": individual,
        "shared_cost": shared,
        "controls": controls,
        "renumber": renumber,
    }


def series(n, pattern, seed):
    if pattern in span.NAMES:
        return list(span.trace(n, pattern, seed))
    rng = random.Random(73100 + seed)
    rows = []
    amount = (
        100000 if pattern == "walk" else 140000 if pattern != "noisy_fall" else 12000000
    )
    for i in range(n):
        fee = 4000
        if pattern == "walk":
            amount = max(30000, amount + rng.randint(-500, 500))
        elif pattern == "stairs":
            amount -= 23 if i % 13 == 0 else 0
        elif pattern == "split_fall":
            amount -= 1
            fee = rng.randrange(8001)
        elif pattern == "noisy_fall":
            amount -= rng.randint(1, 1000)
            fee = rng.randrange(8001)
        else:
            raise ValueError("unknown trajectory")
        rows.append(
            [
                i + 1,
                1798500000000 + i * 60000,
                amount - fee,
                fee,
                True,
                1798500000000 + (n + 1) * 60000,
            ]
        )
    return rows


def unsigned(n):
    while n >= 128:
        yield (n & 127) | 128
        n >>= 7
    yield n


def lean_pair(key, rows, lean):
    # Decision-only binary rival, with no gap map, timestamps or price split.
    body = bytearray((p.pack(["pairs", key, rows[0][0], rows[-1]]) + "\n").encode())
    head = rows[-1][0]
    cost_now = sum(rows[-1][2:4])
    for r, _, u, f in reversed(lean["past"]):
        body.extend(unsigned(head - r))
        body.extend(unsigned(u + f - cost_now))
        head, cost_now = r, u + f
    return bytes(body)


def unpack_unsigned(data):
    """Independent reader for the two study-only binary controls."""
    values = []
    x = shift = 0
    for octet in data:
        x |= (octet & 127) << shift
        if octet & 128:
            shift += 7
            need(shift < 56)
        else:
            need(not shift or octet)
            values.append(x)
            x = shift = 0
    need(shift == 0)
    return values


def read_pairs(payload, key, floor, current):
    first, body = payload.split(b"\n", 1)
    need(json.loads(first) == ["pairs", key, floor, current])
    numbers = iter(unpack_unsigned(body))
    r = current[0]
    amount = sum(current[2:4])
    peaks = []
    for dr, dc in zip(numbers, numbers, strict=True):
        need(dr > 0 and dc > 0)
        r -= dr
        amount += dc
        need(r >= floor)
        peaks.append((r, amount))
    return tuple(peaks)


def read_binary(payload, lean):
    first, body = payload.split(b"\n", 1)
    info = json.loads(first)
    need(info == dict(lean, past=[1798500000000, 60000]))
    start, step = info["past"]
    numbers = iter(unpack_unsigned(body))
    previous = [0, 0, 0]
    rows = []
    for triplet in zip(numbers, numbers, numbers, strict=True):
        for j, value in enumerate(triplet):
            previous[j] += (value >> 1) ^ -(value & 1)
        r, unit, fee = previous
        rows.append([r, start + (r - 1) * step, unit, fee])
    return rows


def stress_case(rows):
    scope = span.KEY
    head = rows[-1][0]
    price = sum(rows[-1][2:4])
    lean = postage.lean(scope, rows)
    step = postage.compact(lean)
    need(postage.expand(step) == lean)
    payload = cover.publish([(scope, rows, 1, head)])
    panel = cover.decode(payload)[tuple(scope)]
    brief = cover.publish([(scope, rows, 1, head)], blocked_positions=False)
    reduced = cover.decode(brief)[tuple(scope)]
    need(
        reduced.peaks == panel.peaks
        and reduced.missing == panel.missing
        and reduced.blocked_count == panel.blocked.bit_count()
    )
    need(panel.peaks == tuple((r, u + f) for r, _, u, f in reversed(lean["past"])))
    need(panel.missing == 0)
    changed = span.compact([r[:4] for r in rows[:-1] if r[4]])
    delta = span.binary(changed, lean)
    binary = span.binary(lean["past"], lean)
    rival = lean_pair(scope, rows, lean)
    need(read_pairs(rival, scope, 1, rows[-1]) == panel.peaks)
    need(read_binary(binary, lean) == lean["past"])
    runs = read_binary(delta, lean)
    need(runs == changed)
    true = decoded = from_runs = price
    peaks = iter(panel.peaks)
    cursor = next(peaks, None)
    for r, _, u, f, ok, _ in reversed(rows[:-1]):
        need(bool(panel.blocked >> (r - 1) & 1) != ok)
        if ok:
            true = max(true, u + f)
        if cursor and cursor[0] == r:
            decoded = cursor[1]
            cursor = next(peaks, None)
        if runs and runs[-1][0] == r:
            from_runs = max(from_runs, sum(runs.pop()[2:]))
        need(true == decoded == from_runs)
    need(cursor is None and not runs)
    bodies = {
        "csv": cost(csv([(scope, rows)])),
        "step": cost(p.pack(step)),
        "delta": cost(delta),
        "binary": cost(binary),
        "pairs": cost(rival),
        "coverage": cost(payload),
        "count": cost(brief),
    }
    bodies["best"] = min(
        (bodies[k] for k in ("csv", "step", "delta", "binary", "pairs")),
        key=lambda x: x[2],
    )
    merged = watch.merge(
        [rows[0]], [r + [True, None] for r in lean["past"]] + [rows[-1]], 1
    )
    retry = [0, 0, 0]
    statuses = []
    for cap in (price - 1, price, true):
        state = {
            "active": True,
            "pending": None,
            "ready": None,
            "rows": [rows[0]],
            "anchor": 1,
            "budget": cap,
        }
        at = rows[-1][1] + 10
        try_first = watch.consider(state, merged, at)
        expected = truth(rows, 1, cap)
        need(cover.decide(panel, 1, cap, at)["status"] == expected)
        answer = try_first["status"]
        retry = plus(retry, bodies["step"])
        if answer == "incomplete":
            retry = plus(retry, bodies["csv"])
            answer = watch.consider(state, rows, at)["status"]
        need(answer == expected)
        statuses.append([answer, int(try_first["status"] == "incomplete")])
    return bodies, retry, statuses, len(panel.peaks)


def stress():
    summary = {}
    for n in SIZES:
        output = {}
        for pattern in PATTERNS:
            bodies = {}
            retry = [0, 0, 0]
            asks = peaks = 0
            for seed in range(SEEDS):
                pieces, paid, states, count = stress_case(series(n, pattern, seed))
                add(bodies, pieces)
                retry = plus(retry, paid)
                asks += sum(s == "ask" for s, _ in states)
                peaks += count
            output[pattern] = {
                "cost": bodies,
                "retry": retry,
                "asks": asks,
                "peaks": peaks,
            }
        summary[str(n)] = output
    return summary


def catalog():
    """Post-hoc cost of a common catalog versus revealing one requested item."""
    groups = []
    summary = {}
    for i in range(128):
        key = [span.KEY[0], f"WX-{i + 100}", span.KEY[-1]]
        rows = series(1440, "variable", i + 500)
        groups.append((key, rows, 1, len(rows)))
        if len(groups) in (1, 16, 64, 128):
            package = cover.publish(groups, blocked_positions=False)
            actual = cover.decode(package)
            need(len(actual) == len(groups))
            each = plus(
                *(cost(cover.publish([g], blocked_positions=False)) for g in groups)
            )
            summary[str(len(groups))] = {
                "all": cost(package),
                "separate": each,
                "detailed": cost(cover.publish(groups)),
            }
    return summary


def replay():
    return {
        "inputs": inputs(),
        "short": enumerate_short(),
        "clerk": replay_clerk(),
        "stress": stress(),
        "catalog": catalog(),
        "anchors": sum(n - 1 for n in SIZES) * len(PATTERNS) * SEEDS,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
    }


def audit(data):
    need(data["inputs"] == inputs())
    need(data["clerk"] == replay_clerk() and data["short"] == enumerate_short())
    need(data["anchors"] == sum(n - 1 for n in SIZES) * len(PATTERNS) * SEEDS)
    need(set(data["stress"]) == set(map(str, SIZES)))
    for n in SIZES:
        groups = data["stress"][str(n)]
        need(set(groups) == set(PATTERNS))
        for group in groups.values():
            costs = group["cost"]
            need(
                set(costs)
                == {
                    "csv",
                    "step",
                    "delta",
                    "binary",
                    "pairs",
                    "coverage",
                    "best",
                    "count",
                }
            )
            need(
                all(
                    len(v) == 3
                    and v[0] == SEEDS
                    and all(type(x) is int and x > 0 for x in v)
                    for v in costs.values()
                )
            )
            need(group["retry"][0] in range(SEEDS * 3, SEEDS * 6 + 1))
            need(
                group["asks"] in range(SEEDS + 1)
                and 0 <= group["peaks"] <= (n - 1) * SEEDS
            )
    for n in (1, 16, 64, 128):
        group = data["catalog"][str(n)]
        need(group["all"][0] == group["detailed"][0] == 1 and group["separate"][0] == n)
    return data


def verified():
    raw = OUT.read_bytes()
    need(clerk.digest(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        data = replay()
        sys.stdout.buffer.write(clerk.encode(data))
    else:
        checked = verified()
        print(checked["anchors"], checked["short"], checked["clerk"]["shared_cost"])

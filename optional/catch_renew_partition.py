"""Offline comparison of screened public snapshots and exact private selection."""

import argparse
import gzip
import itertools
import json
import struct
from collections import Counter, defaultdict

from . import catch_renew_locality as loc

check, encode, sha = loc.check, loc.encode, loc.sha
Proof, Query = loc.Proof, loc.Query
PLAN = loc.PLAN.with_name("catch-renew-partition-plan.ko.md")
OUT = loc.OUT.with_name("catch-renew-partition.json")
PIN = "49ac01f4998c266e525530ae61664727e53986cb62456d8bbcb7c4789199075d"
RESULT = "75b9aa9c9ea8df031ff0ddc2e1ffe493671364f60478e55f3bbb36c5d095b147"
BITS = (8, 12, 16, 20)
WIDTHS = tuple(map(str, BITS))
BODIES = (*WIDTHS, "front")
SIZES = loc.SIZES
SLOTS = loc.SLOTS
FOCI = ("wide", "cheap")
COUNTS = ("n", "target", "age", "miss", "win_bytes", "age_bytes")
CELL = ("query", "reply", "sent", "unique", "decoy")
ROUTE = (
    "calls",
    "atlas",
    "full",
    "warm",
    "reset",
    "patches",
    "resets",
    "union_n",
    "union_b",
)
ROW = loc.TAGGED


def group(tables):
    grouped = defaultdict(list)
    for (p, k, n, j), mask in loc.tagged(range(8), tables).items():
        check(0 < k < 2**20 and 0 < p < n <= 65535 and 0 < mask < 256)
        grouped[k].append((p, n, j, mask))
    return {k: tuple(sorted(rows)) for k, rows in grouped.items()}


def snapshot(t, current, old=None):
    """Full replacement for each changed SKU. Zero mask denotes a deletion."""
    base = old if old is not None else {}
    raw = bytearray()
    prev = 0
    for k in sorted(base.keys() | current.keys()):
        if base.get(k) == current.get(k):
            continue
        for row in current.get(k, ((0, 0, 0, 0),)):
            raw.extend(ROW.pack(k - prev, *row))
            prev = k
    lanes = b"".join(raw[i :: ROW.size] for i in range(ROW.size))
    compressed, data = loc.wrap(lanes)
    prefix = loc.HEADER.pack(
        1 + compressed, t, 0 if old is None else t - 1, 255, len(raw) // ROW.size
    )
    return prefix + data


def restore(blob, t, old=None):
    version, plate, prior, bits, count = loc.HEADER.unpack_from(blob)
    check(
        plate == t
        and prior == (0 if old is None else t - 1)
        and bits == 255
        and version in (1, 2)
    )
    body = blob[8:]
    raw = gzip.decompress(body) if version == 2 else body
    check(len(raw) == count * ROW.size)
    part = bytearray(len(raw))
    for i in range(ROW.size):
        part[i :: ROW.size] = raw[i * count : (i + 1) * count]
    acc = {} if old is None else dict(old)
    k = 0
    for step, p, n, j, mask in ROW.iter_unpack(part):
        k += step
        check(0 < k < 2**20)
        if mask == 0:
            check(step and k in acc and (p, n, j) == (0, 0, 0))
            del acc[k]
            continue
        check(0 < p < n <= 65535 and 1 <= t - j <= 9)
        if step:
            acc[k] = ()
        check(k in acc and not any(mask & i[3] for i in acc[k]))
        acc[k] += ((p, n, j, mask),)
    return acc


def expand(current):
    tables = [{} for _ in range(8)]
    for k, grouped in current.items():
        for p, n, j, mask in grouped:
            for c in range(8):
                if mask & (1 << c):
                    check(k not in tables[c])
                    tables[c][k] = Proof(p, k, n, j)
    return tables


def codes(keys, bits):
    mask = (1 << bits) - 1
    return sorted({k & mask for k in keys})


def pack(selectors, bits):
    check(1 <= len(selectors) <= 16 and bits in BITS)
    value = 0
    for k in selectors:
        check(0 <= k < 2**bits)
        value = (value << bits) | k
    return value.to_bytes((len(selectors) * bits + 7) // 8, "big")


def unpack(raw, bits, n):
    check(1 <= n <= 16 and bits in BITS and len(raw) == (bits * n + 7) // 8)
    value = int.from_bytes(raw, "big")
    check(value < 1 << (bits * n))
    keys = [
        (value >> shift) & ((1 << bits) - 1)
        for shift in range((n - 1) * bits, -1, -bits)
    ]
    check(keys == sorted(set(keys)))
    return keys


def tail(t, r, bits):
    """Bytes of one row before inserting its four-bit query position."""
    age = t - r.when
    check(1 <= age <= 9 and 0 < r.price < r.normal <= 65535 and 0 < r.sku < 1 << 20)
    high = (r.sku >> bits).to_bytes((20 - bits + 7) // 8, "big")
    if r.normal < 4096:
        return age, high + ((r.price << 12) | r.normal).to_bytes(3, "big")
    return 0, high + struct.pack(">BHH", age, r.price, r.normal)


def send(t, req, bits, records):
    pos = {k: i for i, k in enumerate(req)}
    mask = (1 << bits) - 1
    body = bytearray()
    for r in records:
        age, suffix = tail(t, r, bits)
        body.append((pos[r.sku & mask] << 4) | age)
        body.extend(suffix)
    return body


def read(t, req, bits, body):
    nbytes = (20 - bits + 7) // 8
    table = {}
    i = 0
    while i < len(body):
        idx, age = divmod(body[i], 16)
        i += 1
        check(idx < len(req))
        k = int.from_bytes(body[i : i + nbytes], "big") << bits | req[idx]
        i += nbytes
        if age:
            check(i + 3 <= len(body))
            p, n = divmod(int.from_bytes(body[i : i + 3], "big"), 4096)
            i += 3
        else:
            check(i + 5 <= len(body))
            age, p, n = struct.unpack_from(">BHH", body, i)
            check(n >= 4096)
            i += 5
        check(0 < k < 1 << 20 and k not in table and 1 <= age <= 9 and 0 < p < n)
        table[k] = Proof(p, k, n, t - age)
    return table


def frontier(rows):
    selected = []
    latest = -1
    for r in sorted(rows):
        if r.when > latest:
            selected.append(r)
            latest = r.when
    return selected


class Index:
    """Validate all bucket records once, then combine their bytes per request."""

    def __init__(self, t, table, bits):
        self.bits = bits
        self.table = table
        self.chunks = {}
        self.members = defaultdict(list)
        for k in sorted(table):
            self.members[k % 2**bits].append(table[k])
        for code, rows in self.members.items():
            body = send(t, [code], bits, rows)
            check(read(t, [code], bits, body) == {r.sku: r for r in rows})
            self.chunks[code] = [tail(t, r, bits) for r in rows]

    def answer(self, req):
        body = bytearray()
        found = 0
        for idx, code in enumerate(req):
            for age, suffix in self.chunks.get(code, ()):
                body.append((idx << 4) | age)
                body.extend(suffix)
                found += 1
        return body, found


def counter():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "body": {name: dict.fromkeys(CELL, 0) for name in BODIES},
    }


def charge(s, key, query, reply, n, unique, decoy):
    row = s["body"][key]
    for k, v in zip(CELL, (query, reply, n, unique, decoy), strict=True):
        row[k] += v


def tally(s, t, q, table, truth, indices, pools):
    counts = s["counts"]
    exact = sorted(table[k] for k in q.keys if k in table)
    first = exact[0] if exact else None
    best = next((r for r in exact if r.when > q.start), None)
    check((best if best and best.price <= q.budget else None) == truth)
    counts["n"] += 1
    counts["age"] += int(bool(best))
    counts["target"] += int(bool(truth))
    counts["miss"] += int(bool(truth and first != truth))
    for field, r in (("age_bytes", best), ("win_bytes", truth)):
        if r:
            message = send(t, q.keys, 20, [r])
            check(read(t, q.keys, 20, message) == {r.sku: r})
            counts[field] += len(message)
    for bits, index in indices.items():
        selectors = codes(q.keys, bits)
        request = pack(selectors, bits)
        req = unpack(request, bits, len(selectors))
        check(req == selectors)
        reply, n = index.answer(req)
        zipped, wire = loc.wrap(bytes(reply))
        restored = gzip.decompress(wire) if zipped else wire
        got = read(t, req, bits, restored)
        check(len(got) == n and all(table[k] == r for k, r in got.items()))
        check(
            all(got.get(k) == table.get(k) for k in q.keys)
            and loc.candidate(got, q) == truth
        )
        unique = sum(pools[bits][k] == 1 for k in req)
        charge(s, str(bits), len(request), len(wire), n, unique, n - len(exact))
    short = frontier(exact)
    body = send(t, q.keys, 20, short)
    restored = read(t, q.keys, 20, body)
    check(restored == {r.sku: r for r in short} and loc.candidate(restored, q) == truth)
    charge(s, "front", len(pack(q.keys, 20)), len(body), len(short), len(q.keys), 0)


def candidates(history, focus, start):
    seen = history[start]
    keys = sorted((k for k, v in seen.items() if v > 0), key=lambda k: (seen[k], k))
    if focus == "cheap":
        keys = keys[: loc.FIRST]
    check(0 < min(keys) and max(keys) < 2**20)
    return {bits: Counter(k % (1 << bits) for k in keys) for bits in BITS}


def collect(total, s, zones):
    for k, v in s["counts"].items():
        total["counts"][k] += v
    for name, row in s["body"].items():
        for k, v in row.items():
            total["body"][name][k] += v
    total["zones"].append(zones)


def routing(record, panels, prev):
    result = {}
    for slots in SLOTS:
        routes = dict.fromkeys(ROUTE, 0)
        last = set()
        for i, (zones, panel) in enumerate(zip(record["zones"], panels, strict=True)):
            here = {k % slots for k in range(16) if zones & (1 << k)}
            n = len(here)
            calls = len(here & last) if panel["patch"] < panel["full"] else 0
            resets = calls if i % 4 else 0
            routes["calls"] += n
            for k in ("atlas", "full"):
                routes[k] += n * panel[k]
            routes["patches"] += calls
            routes["resets"] += resets
            routes["warm"] += n * panel["full"] + calls * (
                panel["patch"] - panel["full"]
            )
            routes["reset"] += n * panel["full"] + resets * (
                panel["patch"] - panel["full"]
            )
            last = here
        sample = prev[str(slots)]
        check([routes["calls"], routes["atlas"]] == sample["cost"]["atlas"][:2])
        routes["union_n"], routes["union_b"] = sample["cost"]["union"][:2]
        result[str(slots)] = routes
    return result


def replay():
    check(sha(PLAN.read_bytes()) == PIN)
    doc = loc.verify()
    history = loc.source()
    scores = {
        focus: {str(z): {**counter(), "zones": []} for z in SIZES} for focus in FOCI
    }
    panels = []
    previous = None
    for t in range(10, 22):
        tables = [loc.evidence(h, t) for h in history]
        curr = group(tables)
        full = snapshot(t, curr)
        check(restore(full, t) == curr)
        patch = snapshot(t, curr, previous)
        decoded = restore(patch, t, previous)
        check(decoded == curr and expand(decoded) == tables)
        atlas = loc.publish(t, list(range(8)), tables)
        check(atlas == doc["panels"][t - 10]["atlas"])
        panels.append({"atlas": atlas, "full": len(full) - 8, "patch": len(patch) - 8})
        previous = decoded
        indices = [{b: Index(t, table, b) for b in BITS} for table in tables]
        for focus in FOCI:
            s = counter()
            pools = {}
            zones = 0
            for i, q in enumerate(loc.cohort(history, t, "four", focus), 1):
                c = q.scope
                if (c, q.start) not in pools:
                    pools[c, q.start] = candidates(history[c], focus, q.start)
                truth = loc.direct(history[c], t, q)
                tally(s, t, q, tables[c], truth, indices[c], pools[c, q.start])
                zones |= 1 << q.zone
                if i in SIZES:
                    collect(scores[focus][str(i)], s, zones)
    for focus, series in scores.items():
        for z, record in series.items():
            record["routes"] = routing(record, panels, doc["samples"]["four"][focus][z])
    return {"plan": PIN, "locality": loc.RESULT, "panels": panels, "samples": scores}


def audit(record, z, panels, previous):
    check(set(record) == {"counts", "body", "routes", "zones"})
    counts = record["counts"]
    check(set(counts) == set(COUNTS))
    loc.numbers(counts.values())
    n = counts["n"]
    goal = counts["target"]
    check(n == 12 * z and counts["miss"] <= goal <= counts["age"] <= n)
    check(4 * goal <= counts["win_bytes"] <= 6 * goal)
    check(4 * counts["age"] <= counts["age_bytes"] <= 6 * counts["age"])
    check(
        4 * (counts["age"] - goal)
        <= counts["age_bytes"] - counts["win_bytes"]
        <= 6 * (counts["age"] - goal)
    )
    c = previous["1"]["counts"]
    check(goal == c["target"] and n == c["agents"])
    sectors = record["zones"]
    check(len(sectors) == 12)
    loc.numbers(sectors)
    check(all(0 < a < 65536 and a.bit_count() <= z for a in sectors))
    check(set(record["body"]) == set(BODIES))
    full = record["body"]["20"]
    short = record["body"]["front"]
    for name, values in record["body"].items():
        check(set(values) == set(CELL))
        loc.numbers(values.values())
        check(values["unique"] <= 16 * n and values["reply"] <= 8 * values["sent"])
        if name != "front":
            bits = int(name)
            check(n * ((bits + 7) // 8) <= values["query"] <= 2 * bits * n)
            check(values["sent"] - values["decoy"] == full["sent"])
        if name in ("front", "20"):
            check(
                values["query"] == 40 * n
                and values["unique"] == 16 * n
                and not values["decoy"]
            )
    for a, b in itertools.pairwise(WIDTHS):
        left, right = record["body"][a], record["body"][b]
        check(left["unique"] <= right["unique"] and left["sent"] >= right["sent"])
        check(left["query"] <= right["query"])
    check(
        counts["age"] <= short["sent"] <= 9 * n
        and short["sent"] <= full["sent"] <= 16 * n
    )
    check(c["positive"] <= full["sent"])
    check(counts["age_bytes"] <= short["reply"] <= full["reply"])
    check(4 * short["sent"] <= short["reply"] <= 6 * short["sent"])
    check(full["sent"] <= full["reply"] <= 6 * full["sent"])
    check(record["routes"] == routing(record, panels, previous))
    for s, route in record["routes"].items():
        check(set(route) == set(ROUTE))
        loc.numbers(route.values())
        check(0 < route["warm"] <= route["reset"] <= route["full"])
        check(0 <= route["resets"] <= route["patches"] <= route["calls"] <= int(s) * 12)
        check(route["calls"] <= route["union_n"] <= n)


def validate(doc):
    check(set(doc) == {"plan", "locality", "panels", "samples"})
    check(
        sha(PLAN.read_bytes()) == doc["plan"] == PIN and doc["locality"] == loc.RESULT
    )
    previous = loc.verify()
    panels = doc["panels"]
    check(len(panels) == 12 and panels[0]["patch"] == panels[0]["full"])
    for data, ref in zip(panels, previous["panels"], strict=True):
        check(set(data) == {"atlas", "full", "patch"})
        loc.numbers(data.values())
        check(data["atlas"] == ref["atlas"] and data["full"] <= 10 * ref["unique"])
    check(set(doc["samples"]) == set(FOCI))
    for focus, series in doc["samples"].items():
        check(set(series) == set(map(str, SIZES)))
        prev = None
        for z in SIZES:
            sample = series[str(z)]
            audit(sample, z, panels, previous["samples"]["four"][focus][str(z)])
            if prev:
                check(
                    all(
                        a & b == a
                        for a, b in zip(prev["zones"], sample["zones"], strict=True)
                    )
                )
                check(all(prev["counts"][k] <= sample["counts"][k] for k in COUNTS))
                for name, body in sample["body"].items():
                    check(all(prev["body"][name][k] <= body[k] for k in CELL))
            prev = sample
    return doc


def verify():
    raw = OUT.read_bytes()
    doc = json.loads(raw)
    check(sha(raw) == RESULT and encode(doc) == raw)
    return validate(doc)


def costs(doc, focus, size, slots, fee, cache="warm"):
    """Separate origin and last-mile round trip bytes. Do not sum the two."""
    check(type(fee) is int and fee >= 0 and cache in ("warm", "reset", "full"))
    entry = doc["samples"][focus][str(size)]
    c = entry["counts"]
    n = c["n"]
    r = entry["routes"][str(slots)]
    frame = 16 + fee
    edge = r[cache] + frame * r["calls"]
    direct = n * (frame + 67) + 9 * c["target"]
    compact = n * (frame + 43) + c["win_bytes"]
    saved = n * frame + c["win_bytes"]
    bill = {
        "delegate": (direct, direct),
        "compact": (compact, compact),
        "saved": (saved, saved),
        "atlas": (
            r["atlas"] + frame * r["calls"],
            n * frame + size * sum(p["atlas"] for p in doc["panels"]),
        ),
        "public": (edge, n * frame + size * sum(p["full"] for p in doc["panels"])),
        "union": (r["union_b"] + frame * r["union_n"], None),
        "relay": (edge, compact),
        "age": (edge, n * (frame + 41) + c["age_bytes"]),
    }
    for mode, row in entry["body"].items():
        bill[mode] = (edge, n * frame + row["query"] + row["reply"])
    return bill


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    saved = verify()
    if parser.parse_args().replay:
        check(encode(replay()) == encode(saved))
    for name in FOCI:
        print(name, costs(saved, name, 4096, 1, 512))

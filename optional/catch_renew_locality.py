"""Anonymous snapshots across real price plates and synthetic, distinct watch lists."""

import argparse
import gzip
import json
import random
import struct
from collections import Counter, defaultdict
from typing import NamedTuple

from . import catch_renew_stockflags as flags

check, encode, sha = flags.check, flags.encode, flags.sha
PLAN = flags.PLAN.with_name("catch-renew-locality-plan.ko.md")
OUT = flags.OUT.with_name("catch-renew-locality.json")
PIN = "7269cb50ae8360301bc9785238508e6b22411a00a187538ddd15606f8c6347f7"
RESULT = "ffc2d2907ccad9b22d115e82a9b702f5f0a2c80ad3bef73e368dd2e3c77f7c66"
SIZES = (2, 4, 8, 16, 64, 256, 1024, 4096)
SLOTS = (1, 4, 16)
MODES = (
    "delegate",
    "memo",
    "union",
    "sku",
    "shards",
    "scope",
    "store",
    "region",
    "atlas",
    "split",
)
ERRORS = ("lead", "stale", "away", "loose")
CLASSES = ("ok", "proof", "blank", "other", "price", "outside", "skip")
METRICS = (
    "agents",
    "target",
    "positive",
    "missing",
    "sku",
    "store",
    "channel",
    "local",
    "winners",
    "quotes",
    "lists",
    "scopes",
    "second",
    "early_stop",
)
FORMAT = "Origin and device request counts and variable bytes. Add 16 bytes framing plus assumed overhead per request. Union delivery unknown."
IDENT = struct.Struct(">I")
ROW = struct.Struct(">IHHB")
TAGGED = struct.Struct(">IHHBB")
HEADER = struct.Struct(">BBBBI")
PRIVATE = struct.Struct(">HB")
FIRST = 128


class Proof(NamedTuple):
    price: int
    sku: int
    normal: int
    when: int


class Query(NamedTuple):
    zone: int
    scope: int
    start: int
    budget: int
    keys: tuple


def wrap(body):
    """One byte in the shared framing carries the compression flag."""
    if len(body) >= 96:
        compressed = gzip.compress(body, compresslevel=6, mtime=0)
        if len(compressed) < len(body):
            return True, compressed
    return False, body


def size(body):
    zipped, payload = wrap(body)
    check((gzip.decompress(payload) if zipped else payload) == body)
    return len(payload)


def tagged(scopes, tables):
    rows = Counter()
    for i in scopes:
        for record in tables[i].values():
            rows[record] |= 1 << i
    return rows


def publish(t, scopes, tables, part=0):
    """Encode, decode and compare a complete tagged response, including empty scopes."""
    coverage = sum(1 << i for i in scopes)
    check(0 < coverage <= 255 and len(set(scopes)) == len(scopes))
    shared = len(scopes) > 1
    fmt = TAGGED if shared else ROW
    rows = tagged(scopes, tables)
    raw = bytearray()
    for (p, k, n, stamp), mask in sorted(rows.items()):
        check(0 < p < n <= 65535 and 1 <= t - stamp <= 9 and 0 < k < 2**32)
        raw.extend(fmt.pack(k, p, n, t - stamp, *([mask] if shared else [])))
    compressed, body = wrap(bytes(raw))
    # The 8 bytes of response framing include the plate, scope, compression,
    # page/part selector and row count. The separate request prefix is 8 bytes.
    prefix = HEADER.pack(1 + int(compressed), t, coverage, part, len(rows))
    version, plate, bits, page, count = HEADER.unpack(prefix)
    check((plate, bits, page) == (t, coverage, part))
    decoded = gzip.decompress(body) if version == 2 else body
    check(len(decoded) == count * fmt.size)
    views = {i: {} for i in scopes}
    for k, p, n, lag, *m in fmt.iter_unpack(decoded):
        mask = m[0] if shared else bits
        check(mask and mask & bits == mask)
        for i in scopes:
            if mask & (1 << i):
                check(k not in views[i])
                views[i][k] = Proof(p, k, n, plate - lag)
    for i in scopes:
        check(views[i] == tables[i])
    return len(body)


def evidence(history, t):
    """A fixed ten-plate horizon. Latest normal is stored at its actual plate."""
    result = {}
    for k, p in history[t].items():
        if p <= 0:
            continue
        for j in range(t - 1, max(-1, t - 10), -1):
            normal = -history[j].get(k, 0)
            if normal > 0:
                if p < normal:
                    result[k] = Proof(p, k, normal, j)
                break
    return result


def candidate(table, q):
    return min(
        (
            r
            for k in q.keys
            if (r := table.get(k)) and r.when > q.start and r.price <= q.budget
        ),
        default=None,
    )


def direct(history, t, q):
    result = None
    for key in q.keys:
        price = history[t].get(key, 0)
        if not 0 < price <= q.budget:
            continue
        when = normal = 0
        for j in range(q.start + 1, t):
            seen = history[j].get(key, 0)
            if seen < 0:
                when, normal = j, -seen
        if price < normal:
            value = Proof(price, key, normal, when)
            if result is None or value < result:
                result = value
    return result


def outcome(true, chosen):
    if true is None:
        return "outside" if chosen else "skip"
    if not chosen:
        return "blank"
    if true.sku != chosen.sku:
        return "other"
    if true.price != chosen.price:
        return "price"
    return "ok" if true == chosen else "proof"


class Catalog:
    def __init__(self, t, tables):
        self.tables = tables
        self.bulk = {}
        self.head = {}
        self.tail = {}
        self.prices = {}
        for c in range(8):
            self.bulk["scope", c] = publish(t, [c], tables)
            rows = sorted(tables[c].values())
            self.head[c] = {r.sku: r for r in rows[:FIRST]}
            self.tail[c] = {r.sku: r for r in rows[FIRST:]}
            self.prices[c] = rows[FIRST - 1].price if self.tail[c] else None
            for name, part, table in (("lead", 1, self.head), ("rest", 2, self.tail)):
                self.bulk[name, c] = publish(t, [c], table, part)
            pieces = defaultdict(dict)
            for r in rows:
                pieces[r.sku % 64][r.sku] = r
            for code in range(64):
                self.bulk["shard", c, code] = publish(
                    t, [c], {c: pieces[code]}, code + 3
                )
        for i in range(4):
            self.bulk["store", i] = publish(t, [2 * i, 2 * i + 1], tables)
        self.bulk["region", 0] = publish(t, list(range(6)), tables)
        self.bulk["region", 1] = self.bulk["store", 3]
        self.bulk["atlas", 0] = publish(t, list(range(8)), tables)

    def first(self, q):
        r = candidate(self.head[q.scope], q)
        floor = self.prices[q.scope]
        more = r is None and floor is not None and floor <= q.budget
        if more:
            selected = candidate(self.tail[q.scope], q)
        else:
            selected = r
        check(selected == candidate(self.tables[q.scope], q))
        return r, more


def source():
    flags.verify()
    record = flags.d.week.m.inputs()["wool22"][1]
    history = [[] for _ in range(8)]
    for rec, meta in zip(record, flags.d.verify()["inputs"], strict=True):
        rows = flags.load(rec, meta)
        for i, shop in enumerate(flags.SHOPS):
            strict, loose = {}, {}
            for k, (v, m, *_) in rows[shop].items():
                if not v or not m & 1:
                    continue
                key = int(k)
                check(str(key) == k and 0 < key < 2**32 and 0 < abs(v) <= 65535)
                if m == 3:
                    strict[key] = v
                loose[key] = v
            history[2 * i].append(strict)
            history[2 * i + 1].append(loose)
        del rows
    return history


def cohort(history, t, place, focus):
    gen = random.Random(269000 + t)
    pools = {}
    for i in range(8):
        for gap in (3, 7, 10):
            panel = history[i][t - gap]
            items = sorted(
                (k for k, p in panel.items() if p > 0), key=lambda k: (panel[k], k)
            )
            check(len(items) >= 16)
            pools[i, gap] = items[:FIRST] if focus == "cheap" else items
    for _ in range(max(SIZES)):
        shop = gen.randrange(4)
        c = (shop if place == "four" else 1) * 2 + gen.randrange(2)
        gap = gen.choice((3, 7, 10))
        zone = gen.randrange(16)
        keys = tuple(sorted(gen.sample(pools[c, gap], 16)))
        start = t - gap
        budget = sorted(history[c][start][k] for k in keys)[7]
        yield Query(zone, c, start, budget, keys)


def bill(keys, table, t):
    """Optimistic broker sends only unique keys, in one request per cache scope."""
    ids = sorted(keys)
    body = b"".join(IDENT.pack(k) for k in ids)
    reply = b"".join(
        ROW.pack(k, r.price, r.normal, t - r.when) for k in ids if (r := table.get(k))
    )
    return size(body) + size(reply)


def blank():
    return {
        "counts": dict.fromkeys(METRICS, 0),
        "cost": {method: [0, 0, 0, 0] for method in MODES},
        "loss": {name: dict.fromkeys(CLASSES, 0) for name in ERRORS},
    }


class Cache:
    def __init__(self, n):
        self.n = n
        self.seen = defaultdict(set)
        self.keys = defaultdict(set)
        self.stats = blank()

    def charge(self, method, key, amount):
        invoice = self.stats["cost"][method]
        invoice[2] += 1
        invoice[3] += amount
        if key is not None:
            if key in self.seen[method]:
                return
            self.seen[method].add(key)
        invoice[0] += 1
        invoice[1] += amount

    def add(self, cat, q, truth, more, errors, missing):
        c = q.scope
        slot = q.zone % self.n
        t = cat.tables[c]
        b = cat.bulk
        counts = self.stats["counts"]
        counts["agents"] += 1
        counts["target"] += int(truth is not None)
        counts["positive"] += sum(
            k in t and t[k].when > q.start and t[k].price <= q.budget for k in q.keys
        )
        counts["missing"] += missing
        counts["second"] += int(more)
        counts["early_stop"] += int(not more and errors["lead"] == "blank")
        if truth:
            self.seen["winners"].add((slot, c, truth.sku))
        self.seen["lists"].add((slot, c, q.keys))
        for name, kind in errors.items():
            self.stats["loss"][name][kind] += 1
        full = (slot, c, q.keys, q.start, q.budget)
        length = len(q.keys) * IDENT.size + PRIVATE.size + int(bool(truth)) * ROW.size
        self.charge("delegate", None, length)
        self.charge("memo", full, length)
        self.keys[slot, c].update(q.keys)
        for k in q.keys:
            self.seen["products"].add(k)
            self.seen["stores"].add((c // 2, k))
            self.seen["channels"].add((c, k))
            self.charge("sku", (slot, c, k), IDENT.size + (ROW.size if k in t else 0))
        for code in {k % 64 for k in q.keys}:
            self.charge("shards", (slot, c, code), b["shard", c, code])
        for name, index in (
            ("scope", c),
            ("store", c // 2),
            ("region", int(c >= 6)),
            ("atlas", 0),
        ):
            self.charge(name, (slot, index), b[name, index])
        self.charge("split", (slot, c, 1), b["lead", c])
        if more:
            self.charge("split", (slot, c, 2), b["rest", c])

    def save(self, total, t, cat):
        s = self.seen
        p = self.stats
        p["counts"].update(
            sku=len(s["products"]),
            store=len(s["stores"]),
            channel=len(s["channels"]),
            local=len(s["sku"]),
            winners=len(s["winners"]),
            quotes=len(s["memo"]),
            lists=len(s["lists"]),
            scopes=len(self.keys),
        )
        p["cost"]["union"] = [
            len(self.keys),
            sum(bill(keys, cat.tables[c], t) for (_, c), keys in self.keys.items()),
            0,
            0,
        ]
        for k, n in p["counts"].items():
            total["counts"][k] += n
        for method, invoice in p["cost"].items():
            for i, n in enumerate(invoice):
                total["cost"][method][i] += n
        for mode, loss in p["loss"].items():
            for k, n in loss.items():
                total["loss"][mode][k] += n


def scene(history, t, cat, previous, place, focus, scores):
    caches = {s: Cache(s) for s in SLOTS}
    for index, q in enumerate(cohort(history, t, place, focus), 1):
        c = q.scope
        truth = direct(history[c], t, q)
        check(candidate(cat.tables[c], q) == truth)
        lead, more = cat.first(q)
        chosen = {
            "lead": lead,
            "stale": candidate(previous[c], q),
            "away": candidate(cat.tables[c % 2], q),
            "loose": candidate(cat.tables[c | 1], q),
        }
        losses = {name: outcome(truth, r) for name, r in chosen.items()}
        missing = sum(k not in history[c][t] for k in q.keys)
        for s, cache in caches.items():
            cache.add(cat, q, truth, more, losses, missing)
            if index in SIZES:
                cache.save(scores[str(index)][str(s)], t, cat)


def replay():
    check(sha(PLAN.read_bytes()) == PIN)
    history = source()
    samples = {
        place: {
            focus: {str(z): {str(s): blank() for s in SLOTS} for z in SIZES}
            for focus in ("wide", "cheap")
        }
        for place in ("four", "one")
    }
    panels = []
    previous = [evidence(rows, 9) for rows in history]
    for t in range(10, 22):
        tables = [evidence(rows, t) for rows in history]
        cat = Catalog(t, tables)
        panels.append(
            {
                "counts": [len(table) for table in tables],
                "unique": len(tagged(range(8), tables)),
                "scope": [cat.bulk["scope", i] for i in range(8)],
                "store": [cat.bulk["store", i] for i in range(4)],
                "region": [cat.bulk["region", i] for i in range(2)],
                "atlas": cat.bulk["atlas", 0],
            }
        )
        for place, cohorts in samples.items():
            for focus, scores in cohorts.items():
                scene(history, t, cat, previous, place, focus, scores)
        previous = tables
    return {
        "plan": PIN,
        "flags": flags.RESULT,
        "format": FORMAT,
        "panels": panels,
        "samples": samples,
    }


def numbers(values):
    check(all(type(n) is int and n >= 0 for n in values))


def audit(sample, z, slots, one):
    check(set(sample) == {"counts", "cost", "loss"})
    counts, bills, loss = sample["counts"], sample["cost"], sample["loss"]
    check(
        set(counts) == set(METRICS)
        and set(bills) == set(MODES)
        and set(loss) == set(ERRORS)
    )
    numbers(counts.values())
    n = counts["agents"]
    target = counts["target"]
    scopes = counts["scopes"]
    check(n == z * 12 and target <= n and target <= counts["positive"] <= 16 * target)
    check(counts["positive"] + counts["missing"] <= 16 * n)
    check(
        16 * 12
        <= counts["sku"]
        <= counts["store"]
        <= counts["channel"]
        <= counts["local"]
        <= 16 * n
    )
    check(12 <= scopes <= 12 * slots * (2 if one else 8))
    check(scopes <= counts["lists"] <= counts["quotes"] <= n)
    check(
        counts["winners"] <= target
        and counts["second"] <= n
        and not counts["early_stop"]
    )
    for name, billrow in bills.items():
        numbers(billrow)
        a, b, c, d = billrow
        if name != "union":
            check(0 < a <= c and b <= d)
    check(bills["delegate"] == [n, 67 * n + 9 * target] * 2)
    check(
        bills["memo"][2:] == bills["delegate"][2:]
        and bills["memo"][0] == counts["quotes"]
    )
    check(
        bills["union"][0] == bills["scope"][0] == scopes
        and bills["union"][2:] == [0, 0]
    )
    check(bills["sku"][0] == counts["local"] and bills["sku"][2] == 16 * n)
    check(
        scopes <= bills["shards"][0] <= counts["local"]
        and n <= bills["shards"][2] <= 16 * n
    )
    check(12 <= bills["atlas"][0] <= bills["region"][0] <= bills["store"][0] <= scopes)
    check(all(bills[k][2] == n for k in ("scope", "store", "region", "atlas")))
    check(
        scopes <= bills["split"][0] <= 2 * scopes
        and bills["split"][2] == n + counts["second"]
    )
    if one:
        check(counts["sku"] == counts["store"])
        check(bills["atlas"][0] == bills["region"][0] == bills["store"][0])
    for name, errors in loss.items():
        numbers(errors.values())
        check(set(errors) == set(CLASSES) and sum(errors.values()) == n)
        check(errors["skip"] + errors["outside"] == n - target)
        if name == "lead":
            check(errors["ok"] + errors["blank"] == target and not errors["outside"])
            check(errors["blank"] <= counts["second"])


def validate(doc):
    check(sha(PLAN.read_bytes()) == doc["plan"] == PIN and doc["flags"] == flags.RESULT)
    check(doc["format"] == FORMAT and len(doc["panels"]) == 12)
    check(set(doc) == {"plan", "flags", "format", "panels", "samples"})
    for panel in doc["panels"]:
        for key, length in (("scope", 8), ("store", 4), ("region", 2), ("counts", 8)):
            numbers(panel[key])
            check(len(panel[key]) == length)
        numbers([panel["unique"], panel["atlas"]])
        check(max(panel["counts"]) <= panel["unique"] <= sum(panel["counts"]))
        check(
            all(
                b <= ROW.size * n
                for b, n in zip(panel["scope"], panel["counts"], strict=True)
            )
        )
        check(panel["atlas"] <= TAGGED.size * panel["unique"])
        check(panel["region"][1] == panel["store"][3])
    check(set(doc["samples"]) == {"one", "four"})
    for place, samples in doc["samples"].items():
        check(set(samples) == {"wide", "cheap"})
        for series in samples.values():
            check(set(series) == set(map(str, SIZES)))
            for i, z in enumerate(SIZES):
                area = series[str(z)]
                check(set(area) == set(map(str, SLOTS)))
                prev = None
                for s in SLOTS:
                    row = area[str(s)]
                    audit(row, z, s, place == "one")
                    if prev:
                        check(row["loss"] == prev["loss"])
                        for name in METRICS:
                            a, b = prev["counts"][name], row["counts"][name]
                            check(
                                a <= b
                                if name
                                in {"winners", "local", "scopes", "lists", "quotes"}
                                else a == b
                            )
                        for name, invoice in row["cost"].items():
                            old = prev["cost"][name]
                            check(old[0] <= invoice[0] and old[2:] == invoice[2:])
                            check(name == "union" or old[1] <= invoice[1])
                    if i:
                        smaller = series[str(SIZES[i - 1])][str(s)]
                        check(
                            all(
                                smaller["counts"][k] <= row["counts"][k]
                                for k in METRICS
                            )
                        )
                        for name, loss in row["loss"].items():
                            check(
                                all(
                                    smaller["loss"][name][k] <= loss[k] for k in CLASSES
                                )
                            )
                    prev = row
    return doc


def verify():
    body = OUT.read_bytes()
    data = json.loads(body)
    check(sha(body) == RESULT and encode(data) == body)
    return validate(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = verify()
    if parser.parse_args().replay:
        check(encode(replay()) == encode(doc))
    for z in SIZES:
        case = doc["samples"]["four"]["wide"][str(z)]["1"]
        print(
            z,
            case["counts"]["target"],
            {k: r[0] * 528 + r[1] for k, r in case["cost"].items()},
        )

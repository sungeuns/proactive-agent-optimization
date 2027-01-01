"""Exercise the actual merchant codec against fully decodable synthetic histories."""

import gzip
import json
import zlib
from collections import Counter
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstrelay_html as html
from tools import offerwatch_renew_firstrelay_pack as pack

relay = pack.relay
need = relay.need
ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-firstrelay-transfer-plan.ko.md"
START = 1798700000
POLICIES = ("auto", "dense", "changes")
SHARES = {"1": "A1_", "10": "A", "100": ""}
COST = ("full", "packet", *POLICIES, "only1", "only10")
SCENARIOS = {
    "quiet": (200, 12, "flat", 0),
    "shipping": (200, 12, "fee", 0),
    **{
        f"{m}{rate}": (200, 12, m, rate)
        for m in ("price", "mixed")
        for rate in (1, 10, 50, 90, 100)
    },
    "growth": (200, 12, "growth", 10),
    "tiny": (2, 12, "mixed", 100),
    "limit": (1000, 128, "mixed", 100),
}


def pins():
    files = [
        PLAN,
        Path(__file__),
        Path(pack.__file__),
        Path(html.__file__),
        Path(relay.__file__),
        Path(relay.desk.public.__file__),
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files}


def identity(i):
    prefix = "A1_" if i % 100 == 0 else "A2_" if i % 100 < 10 else "B_"
    return 1000000 - i, prefix + sha256(str(i).encode()).hexdigest()[:12]


def generate(count, ticks, mode, percent):
    doc = {
        "format": relay.FORMAT,
        "shop": "lab",
        "series": "probe",
        "until": START + 3600,
        "from": 0,
        "to": ticks,
        "frames": [],
    }
    current = {}
    seen = []
    events = Counter()
    for t in range(ticks):
        n = (count * (t + 1)) // ticks if mode == "growth" else count
        edits = []
        fee = 5000 + (t % 2 if mode in ("fee", "growth", "mixed") else 0)
        amount = len(current) * percent // 100
        chosen = {(37 * i + 13 * t) % len(current) for i in range(amount)}
        need(len(chosen) == amount)
        for i in range(n):
            if i >= len(current):
                p = 95000 if i % 3 else 94999
                events["first" if not t else "new"] += 1
            elif i in chosen:
                prior = current[i]
                value = 90000 + (t * 1051 + i * 11717) % 10000
                options = [value] if mode == "price" else [None, 0, value, 95000, 95001]
                p = options[(i + t) % len(options)]
                if p == prior:
                    p = 94999 if prior != 94999 else 95001
                events["missing" if p is None else "out" if p == 0 else "price"] += 1
            else:
                continue
            current[i] = p
            edits.append([*identity(i), p])
        doc["frames"].append([t + 1, START + 10 * t, fee, sorted(edits)])
        seen.append(
            [
                t + 1,
                START + 10 * t,
                fee,
                sorted([*identity(i), v] for i, v in current.items()),
            ]
        )
    for (seq, t, fee, items), expected in zip(relay.snapshots(doc), seen, strict=True):
        need(
            [seq, t, fee, sorted([key, sku, v] for sku, (key, v) in items.items())]
            == expected
        )
    return doc, seen, dict(events)


def truth(rows):
    records = {}
    for j, _, fee, items in rows:
        for key, sku, v in items:
            if sku not in records and not v:
                continue
            entry = records.setdefault(sku, [j, False, False])
            if j < len(rows):
                entry[1] |= bool(v and v + fee > 100000)
                entry[2] |= v == 0
    expected = {}
    seq, _, fee, latest = rows[-1]
    for key, sku, v in latest:
        if not v or v + fee > 100000:
            continue
        first, high, off = records[sku]
        if not high and not off:
            continue
        why = "both" if high and off else "discount" if high else "restock"
        expected[sku] = {
            "id": key,
            "sku": sku,
            "price": v,
            "fee": fee,
            "total": v + fee,
            "reason": why,
            "first": first,
            "seq": seq,
        }
    return expected


def gzip_json(body):
    wire = pack.compress(body)
    raw = pack.decompress(wire)
    need(raw == body)
    return len(wire), raw


def chunk(full, rows, start, end):
    head = relay.cut(full, end)
    old = relay.cut(full, start) if start else None
    part = relay.packet(head, start)
    r = {}
    r["packet"], copy = gzip_json(part)
    need(relay.merge(old, copy) == head)
    for share, prefix in SHARES.items():
        views = [
            [j, t, f, [item for item in values if item[1].startswith(prefix)]]
            for j, t, f, values in rows[start:end]
        ]
        cost, _ = gzip_json(part | {"frames": views})
        r["full" if not prefix else "only" + share] = cost
    for policy in POLICIES:
        encoded = pack.write(head, start, policy)
        restored = pack.read(encoded, old)
        need(restored == head)
        r[policy] = len(encoded)
        if policy == "auto":
            r["vectors"] = sum(
                frame[3] == "v" for frame in pack.decompress(encoded)[-2]
            )
    return r


def measure(*args):
    doc, rows, events = generate(*args)
    n = doc["to"]
    oracle = truth(rows)
    decisions = {}
    for share, prefix in SHARES.items():
        result = relay.decisions(
            doc, 1, 100000, "either", rows[-1][1], prefix=prefix or None
        )
        need(result == {k: v for k, v in oracle.items() if k.startswith(prefix)})
        decisions[share] = len(result)
    body = html.render(doc)
    wire = gzip.compress(body.encode(), compresslevel=6, mtime=0)
    need(html.parse(gzip.decompress(wire).decode()) == doc)
    runs = {"cold": [chunk(doc, rows, 0, n)]}
    if n < 128:
        first = chunk(doc, rows, 0, 1)
        runs["return"] = [first, chunk(doc, rows, 1, n)]
        runs["each"] = [first, *[chunk(doc, rows, i, i + 1) for i in range(1, n)]]
    return {"events": events, "decisions": decisions, "html": len(wire), "runs": runs}


def capture():
    return {
        "sources": pins(),
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "cases": {name: measure(*args) for name, args in SCENARIOS.items()},
    }


if __name__ == "__main__":
    print(json.dumps(capture(), indent=2, sort_keys=True))

"""Offline re-encoding of 16-item public tables. No client or network operations."""

import base64
import gzip
import json
from collections import Counter

from . import catch_renew_broadcast as b

p, need, root = b.p, b.need, b.ROOT
encode = p.html.encode
PLAN = root / "research/catch-renew-wirecost-plan.ko.md"
PLAN_SHA = "06c1a91b31cbb5cc243d651ae32b08019f9b6255f13b041b2fe309eb7d5861a7"
FILE = root / "results/measured/catch-renew-wirecost.json"
PIN = "deacf2660ca3fbf8d5b3ea4287e9a60844d7f82011ec7c89aac1dde3af057592"
N = len(b.KEYS)
FULL = ("public", "positions", "columns")
DIFF = ("rows", "cells", "trusted")
COST = ("raw", "gzip", "smaller")
# Exploratory controls. Distinct tags keep wire sizes comparable.
TAGS = {
    "positions": "p",
    "columns": "c",
    "rows": "r",
    "cells": "m",
    "trusted": "t",
    "offsets": "o",
    "compact": "s",
}
PATCH = (*DIFF, "compact")


def reference_for(mode, base, version):
    if mode == "trusted":
        return version
    hexdigest = b.sha(base.encode())
    if mode == "compact":
        return base64.b64encode(bytes.fromhex(hexdigest)).decode()
    return hexdigest


def offset(j, x, clock, decode=False):
    # 1-based column after SKU. Zero is the distinct missing marker.
    if x and j == 2:
        return x + clock if decode else x - clock
    if x and j == 3:
        return clock + 1 - x
    return x


def vector(col):
    """For an empty or ordinary vector use an array. A pair progression uses a nested pair."""
    if not col:
        return []
    if max(col) == min(col):
        return col[0]
    step = col[1] - col[0]
    pattern = [[col[0], step]]
    if all(x == col[0] + j * step for j, x in enumerate(col)) and len(
        encode(pattern)
    ) < len(encode(col)):
        return pattern
    return list(col)


def expand(col, n):
    if type(col) is int:
        return [col] * n
    if col and type(col[0]) is list:
        ((start, step),) = col
        return [start + i * step for i in range(n)]
    need(len(col) == n)
    return col


def pack(mode, raw, base=None):
    if mode == "public":
        return raw
    v, clock, rows = json.loads(raw)
    values = [r[1:] for r in rows]
    head = [v, clock, TAGS[mode]]
    if mode == "positions":
        body = values
    elif mode in ("columns", "offsets"):
        if mode == "offsets":
            values = [[offset(j, x, clock) for j, x in enumerate(r, 1)] for r in values]
        body = [vector(c) for c in zip(*values, strict=True)]
    else:
        need(mode in PATCH and base)
        old, _, prev = json.loads(base)
        need(old < v)
        head.append(reference_for(mode, base, old))
        if mode == "rows":
            body = [[i, *r] for i, r in enumerate(values) if r != prev[i][1:]]
        else:
            body = []
            for j, col in enumerate(zip(*values, strict=True), 1):
                changed = [i for i, x in enumerate(col) if x != prev[i][j]]
                if changed:
                    body.append(
                        [
                            j,
                            sum(1 << i for i in changed),
                            vector(
                                [
                                    offset(j, col[i], clock)
                                    if mode == "compact"
                                    else col[i]
                                    for i in changed
                                ]
                            ),
                        ]
                    )
    return encode([*head, body])


def unpack(mode, packet, at, proof, base=None):
    """Only for packets from pack(). Verify canonical round trips on the pinned corpus."""
    if mode == "public":
        raw = packet
    else:
        v, clock, kind, *reference, body = json.loads(packet)
        need(kind == TAGS[mode])
        if mode in (*FULL, "offsets"):
            values = (
                body
                if mode == "positions"
                else zip(*(expand(c, N) for c in body), strict=True)
            )
            rows = [[sku, *r] for sku, r in zip(b.KEYS, values, strict=True)]
            if mode == "offsets":
                for r in rows:
                    r[1:] = [offset(j, x, clock, True) for j, x in enumerate(r[1:], 1)]
        else:
            need(mode in PATCH and base)
            old, _, rows = p.read(base, at, proof)
            need(old < v and reference == [reference_for(mode, base, old)])
            if mode == "rows":
                for i, *r in body:
                    rows[i][1:] = r
            else:
                for j, mask, items in body:
                    indices = [i for i in range(N) if mask & (1 << i)]
                    for i, x in zip(indices, expand(items, len(indices)), strict=True):
                        rows[i][j] = (
                            offset(j, x, clock, True) if mode == "compact" else x
                        )
        raw = encode([v, clock, rows])
    p.read(raw, at, proof)
    need(pack(mode, raw, base) == packet)
    return raw


def size(raw):
    plain = raw.encode("ascii")
    packed = gzip.compress(plain, compresslevel=9, mtime=0)
    need(gzip.decompress(packed) == plain)
    return [len(plain), len(packed), min(len(plain), len(packed))]


def add(*parts):
    return [sum(c) for c in zip(*parts, strict=True)]


def measure(c):
    need(c["revoked"] is None)
    source = b.recover(c)
    at = c["at"]
    actual = c["picks"]["proof"]
    costs = {}
    checks = {}
    changes = sum(
        x[2] == 0 for x in json.loads(p.public(2, c["docs"]["2"], "fresh"))[2]
    )
    for proof in (True, False):
        channel = "proof" if proof else "fresh"
        tables = [p.public(i, c["docs"][str(i)], channel) for i in range(1, 4)]
        base = tables[0]
        start = pack("columns", base)
        need(unpack("columns", start, at, proof) == base)
        prefix = "proof" if proof else "current"
        costs[prefix + "_start"] = size(start)
        configs = (
            [(m, m, False) for m in FULL + PATCH + ("offsets",)]
            if proof
            else [
                ("current_full", "columns", False),
                ("current_only", "cells", False),
                ("current_only_trusted", "trusted", False),
            ]
        )
        configs += [
            (prefix + "_replay" + ("_trusted" if m == "trusted" else ""), m, True)
            for m in ("cells", "trusted")
        ]
        configs.extend(
            [(prefix + "_replay_" + m, m, True) for m in ("offsets", "compact")]
        )
        for name, mode, replay in configs:
            logs = [[json.loads(base)[1], "1", base]]
            parts = []
            packets = []
            for raw in tables[1:] if replay else tables[2:]:
                last = logs[-1][2] if mode in PATCH else None
                msg = pack(mode, raw, last)
                restored = unpack(mode, msg, at, proof, last)
                need(restored == raw)
                v, t, _ = json.loads(restored)
                logs.append([t, str(v), restored])
                parts.append(size(msg))
                packets.append(msg)
            costs[name] = add(*parts)
            choice = p.decide(
                {**source, channel: logs}, c["since"], at, c["watch"], True
            )[channel]
            checks[name] = choice
            if replay:
                combined = "[" + ",".join(packets) + "]"
                need([encode(x) for x in json.loads(combined)] == packets)
                costs[name + "_batch"] = size(combined)
                checks[name + "_batch"] = choice
            if proof or replay:
                need(choice == actual)
    need(
        checks["current_full"]
        == checks["current_only"]
        == checks["current_only_trusted"]
    )
    return {
        "j": c["j"],
        "changes": changes,
        "chosen": actual,
        "decisions": checks,
        "costs": costs,
    }


def summarize(rows):
    totals = {m: add(*(r["costs"][m] for r in rows)) for m in rows[0]["costs"]}
    startup = {}
    for m, cost in totals.items():
        if not m.endswith("_start"):
            startup[m] = add(
                totals["current_start" if m.startswith("current") else "proof_start"],
                cost,
            )
    # Already known loss: send columns directly. Late loss: one failed direct patch, then columns.
    late = {m: add(totals[m], totals["columns"]) for m in DIFF}
    late["compact_then_offsets"] = add(totals["compact"], totals["offsets"])
    return {
        "count": len(rows),
        "changed_counts": dict(
            sorted(Counter(str(r["changes"]) for r in rows).items())
        ),
        "selected": sum(bool(r["chosen"]) for r in rows),
        "decision_matches": {
            m: sum(r["decisions"][m] == r["chosen"] for r in rows)
            for m in rows[0]["decisions"]
        },
        "bytes": totals,
        "with_initial_columns": startup,
        "late_loss": late,
    }


def compute():
    need(b.sha(PLAN.read_bytes()) == PLAN_SHA)
    record = b.read()
    original = b.audit(record)
    cases = record["main"]["cases"]
    rows = [measure(c) for c in cases if c["revoked"] is None]
    need(len(rows) == 17)
    groups = {
        name: summarize([r for r in rows if test(r["changes"])])
        for name, test in (
            ("all", lambda n: True),
            ("none", lambda n: n == 0),
            ("one", lambda n: n == 1),
            ("many", lambda n: n > 1),
        )
    }
    return {
        "source_sha256": b.PIN,
        "plan_sha256": PLAN_SHA,
        "observed_18_hit_goal_requests_body": b.summary(original),
        "order": list(COST),
        "groups": groups,
        "records": rows,
    }


def audit():
    raw = FILE.read_bytes()
    need(b.sha(raw) == PIN)
    result = compute()
    need(result == json.loads(raw))
    return b.sha(raw), result["groups"]["all"]["bytes"]


if __name__ == "__main__":
    print(audit())

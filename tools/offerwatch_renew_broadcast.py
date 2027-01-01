"""Closed sixteen-item profile. This selects a candidate, never an authorized order."""

import hashlib
import json

from tools import offerwatch_renew_bell as html

need = html.require
CHANNELS = ("fresh", "journal", "proof")
ARMS = (*html.MODES, "visit", *CHANNELS)


def tag(raw):
    return '"' + hashlib.sha256(raw.encode("ascii")).hexdigest() + '"'


def public(phase, snapshot, mode):
    started, finished, items = snapshot
    need(mode in ARMS and phase in (1, 2, 3) and started <= finished)
    rows = [
        [k, price, end or 0, stamp, amount]
        for k, price, on, _, end, stamp, amount in items
    ]
    if mode in html.MODES:
        return html.document(rows, mode)
    return html.encode(
        [phase, finished, [r if mode == "proof" else r[:3] for r in rows]]
    )


def read(raw, at, proof):
    need(type(raw) is str and raw.isascii() and len(raw) <= 4096)
    key, tick, rows = json.loads(raw)
    need(
        html.valid(key, 3)
        and html.valid(tick, at)
        and type(rows) is list
        and len(rows) == 16
    )
    need(html.encode([key, tick, rows]) == raw and type(proof) is bool)
    for sku, row in zip(html.NAMES, rows, strict=True):
        need(type(row) is list and len(row) == (5 if proof else 3) and row[0] == sku)
        price, end = row[1:3]
        need(
            html.valid(price, 9999999999)
            and (
                html.valid(end)
                and tick < end
                or type(end) is int
                and end == 0
                and price == 120000
            )
        )
        if proof:
            a, b = row[3:]
            need(
                type(a) is int
                and type(b) is int
                and ((a == b == 0) or (html.valid(a, tick) and b == 120000))
            )
    return key, tick, rows


def decide(logs, since, at, watch, consent):
    need(type(consent) is bool and type(watch) is int and 0 <= watch < 65536)
    picks = dict.fromkeys(ARMS)
    if not consent:
        return picks
    need(set(logs) == set(ARMS))

    def pick(rows):
        candidates = []
        for i, r in enumerate(rows):
            k, unit, end, a, b = r
            if (
                watch & (1 << i)
                and end - at >= 1400
                and unit + 4000 <= 100000
                and a is not None
                and since < a <= at
                and unit < b
            ):
                candidates.append((unit, k))
        return min(candidates)[1] if candidates else None

    for m in html.MODES:
        first, last = logs[m]
        need(
            first[2] == 200
            and last[2] in (200, 304)
            and since <= first[0] <= first[1] <= last[0] <= last[1] <= at
        )
        for start, finish, status, etag, data in (first, last):
            need(
                tag(data) == etag and html.document(html.parse(data, finish), m) == data
            )
        need(last[2] != 304 or first[3:] == last[3:])
        picks[m] = pick(html.parse(last[4], at))
    (visit,) = logs["visit"]
    need(visit[2] == 200 and tag(visit[-1]) == visit[3])
    step, observed, middle = read(visit[4], visit[1], False)
    need(step == 2 and since < observed <= visit[1] <= at)
    rows = html.parse(logs["plain"][-1][4], at)
    picks["visit"] = pick(
        [
            [*r[:3], observed, m[1] if m[2] == 0 else 0]
            for m, r in zip(middle, rows, strict=True)
        ]
    )
    for channel in CHANNELS:
        prefix = 0
        memory = {}
        seen = {}
        latest = None
        for received, transport, data in logs[channel]:
            need(since <= received <= at and transport in ("1", "2", "3", "4"))
            version, ts, prices = read(data, received, channel == "proof")
            need(ts >= since)
            if version in seen:
                need(data == seen[version])
            if version <= prefix:
                continue
            need(ts >= memory.get("last", since))
            seen[version] = data
            memory["last"] = ts
            prefix = version
            for r in prices:
                if r[2] == 0:
                    memory[r[0]] = (ts, r[1])
            latest = prices
        if prefix == 3:
            picks[channel] = pick(
                [r if len(r) == 5 else [*r, *memory.get(r[0], (0, 0))] for r in latest]
            )
    return picks

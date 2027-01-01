"""Offline test of prior rebounds as a tie-breaker among first observed price cuts."""

import argparse
import base64
import csv
import hashlib
import json
import struct
import zlib
from collections import defaultdict
from fractions import Fraction
from typing import NamedTuple

from tools.sale_times import require, unique

from .directory_history import ROOT, SOURCES
from .directory_transfer import PIN
from .url_history import PINS as URL

OUT = ROOT / "results/patience-history.json"
PINS = {**PIN, "2026-06": URL["2026-06"]}
SIZE, DAYS, CAP = 10000, 14, 100
ORDERS = 9
MODES = ("round", "unseen", "pair", "marginal")
ROW = struct.Struct("<HHHHHB")
DIGEST = "61bbafbb2d7381dda2a6d9fb8fee3f38c66d43a822975f0df6370cbadfedb353"


def cents(text):
    whole, dot, decimal = text.partition(".")
    require(whole.isdigit() and (not dot or (decimal.isdigit() and len(decimal) <= 2)))
    amount = int(whole) * 100 + int(decimal.ljust(2, "0"))
    require(amount > 0)
    return amount


def daily(month):
    path = SOURCES / f"pricecatcher_{month}.csv"
    with path.open("rb") as raw:
        require(hashlib.file_digest(raw, "sha256").hexdigest() == PINS[month])
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        require(next(reader) == ["date", "premise_code", "item_code", "price"])
        row = next(reader, None)
        for day in range(1, 30):
            stamp = f"{month}-{day:02d}"
            prices = {}
            while row and row[0] == stamp:
                _, shop, item, text = row
                key = (int(shop), int(item))
                require(key not in prices)
                prices[key] = cents(text)
                row = next(reader, None)
            require(row is None or row[0] > stamp)
            yield prices


def history(frames):
    """Use calendar triples entirely before registration. Empty dates stay empty."""
    groups = [defaultdict(lambda: [0, 0]) for _ in range(3)]
    counts = []
    first = low = {}
    drops = rebounds = incomplete = 0
    for _ in range(DAYS):
        today = next(frames)
        counts.append(len(today))
        for key, middle in low.items():
            if first.get(key, 0) <= middle:
                continue
            if key not in today:
                incomplete += 1
                continue
            recovered = today[key] >= first[key]
            rebounds += recovered
            drops += 1
            for subset, k in zip(groups, (key, *key), strict=True):
                record = subset[k]
                record[0] += recovered
                record[1] += 1
        first, low = low, today
    meta = {
        "counts": counts,
        "drops": drops,
        "rebounds": rebounds,
        "missing_next": incomplete,
    }
    return groups, meta


def ranks(keys, groups, meta):
    # Equal weight of two historical drops at the pre-enrollment global rate.
    pooled = Fraction(meta["rebounds"], meta["drops"]) if meta["drops"] else Fraction(0)

    def rate(group, key):
        yes, n = groups[group].get(key, (0, 0))
        return (yes + 2 * pooled) / (n + 2)

    def ordinal(scores):
        levels = {r: i for i, r in enumerate(sorted(set(scores)))}
        return [levels[r] for r in scores]

    direct = ordinal([rate(0, key) for key in keys])
    marginal = ordinal([rate(1, s) + rate(2, i) for s, i in keys])
    support = [groups[0].get(k, (0, 0))[1] for k in keys]
    return direct, marginal, support


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def capture(month):
    frames = daily(month)
    groups, meta = history(frames)
    base = next(frames)
    require(len(base) >= SIZE)
    keys = sorted(base, key=lambda k: sha(f"twin-v1/{month}/{k[0]}/{k[1]}"))[:SIZE]
    pair, marginal, support = ranks(keys, groups, meta)
    meta["counts"].append(len(base))
    bits = [[0, 0, 0] for _ in keys]
    for d in range(DAYS):
        frame = next(frames)
        meta["counts"].append(len(frame))
        for key, row in zip(keys, bits, strict=True):
            if key in frame:
                row[0] |= 1 << d
                if frame[key] < base[key]:
                    row[1] |= 1 << d
                if 5 * frame[key] <= 4 * base[key]:
                    row[2] |= 1 << d
    raw = b"".join(
        ROW.pack(*row, pair[i], marginal[i], support[i]) for i, row in enumerate(bits)
    )
    return {**meta, "flags": base64.b64encode(zlib.compress(raw, 9)).decode()}


class Record(NamedTuple):
    seen: int
    lower: int
    large: int
    pair: int
    marginal: int
    support: int


def unpack(panel):
    require(set(panel) == {"counts", "drops", "rebounds", "missing_next", "flags"})
    require(len(panel["counts"]) == 29 and panel["counts"][14] >= SIZE)
    require(0 <= panel["rebounds"] <= panel["drops"])
    decoder = zlib.decompressobj()
    raw = decoder.decompress(
        base64.b64decode(panel["flags"], validate=True), SIZE * ROW.size + 1
    )
    require(len(raw) == SIZE * ROW.size and decoder.eof and not decoder.unused_data)
    rows = [Record(*values) for values in ROW.iter_unpack(raw)]
    for r in rows:
        require(r.seen < 1 << DAYS and not r.lower & ~r.seen and not r.large & ~r.lower)
        require(r.support <= 12 and max(r.pair, r.marginal) < SIZE)
    return rows, hashlib.sha256(raw).hexdigest()


def classify(row):
    """Post-hoc outcomes. A gap can neither close a spell nor count as a return."""
    path = "".join(
        "L" if row.lower & 1 << d else "N" if row.seen & 1 << d else "?"
        for d in range(DAYS)
    )
    start = path.find("L")
    end = start
    while 0 <= end < DAYS and path[end] == "L":
        end += 1
    closed = start >= 0 and end < DAYS and path[end] == "N" and "?" not in path[:start]
    within = (1 << end) - (1 << start) if closed else 0
    return {
        "within": within,
        "one": within if end == start + 1 else 0,
        "next": 1 << start if start >= 0 and path[start + 1 : start + 2] == "N" else 0,
        "any": row.lower,
        "large": row.large,
    }


def trial(rows, order, mode, cap=CAP):
    require(mode in MODES)
    pending = dict.fromkeys(order)
    checks = missing = 0
    hits = [0] * len(rows)
    ever = set()
    for day in range(DAYS):
        bit = 1 << day
        if mode == "round":
            picks = list(pending)[:cap]
        else:
            active = [i for i in pending if rows[i].lower & bit]
            first = [i for i in active if i not in ever]
            if mode in ("pair", "marginal"):
                first.sort(key=lambda i: getattr(rows[i], mode), reverse=True)
            picks = (first + [i for i in active if i in ever])[:cap]
            ever.update(active)
        checks += len(picks)
        for i in picks:
            del pending[i]
            if rows[i].lower & bit:
                hits[i] = bit
            else:
                missing += not (rows[i].seen & bit)
                pending[i] = None
    return hits, {"checks": checks, "missing": missing}


def evaluate(rows, events, order):
    methods, matches = {}, {}
    for mode in MODES:
        hits, summary = trial(rows, order, mode)
        matched = {
            metric: {i for i, hit in enumerate(hits) if hit & events[i][metric]}
            for metric in events[0]
        }
        summary.update({k: len(v) for k, v in matched.items()})
        require(
            summary["one"] <= summary["within"] <= summary["any"] <= summary["checks"]
        )
        require(summary["one"] <= summary["next"] <= summary["any"])
        require(mode == "round" or summary["checks"] == summary["any"])
        matches[mode] = matched
        methods[mode] = summary
    for mode in ("pair", "marginal"):
        methods[mode]["switch"] = {
            k: [len(v - matches["unseen"][k]), len(matches["unseen"][k] - v)]
            for k, v in matches[mode].items()
        }
        methods[mode]["unsupported"] = {
            k: sum(rows[i].support == 0 for i in v)
            - sum(rows[i].support == 0 for i in matches["unseen"][k])
            for k, v in matches[mode].items()
        }
    return methods


def study(month, rows):
    events = [classify(row) for row in rows]
    counts = {k: sum(bool(e[k]) for e in events) for k in events[0]}
    counts["gaps"] = sum(r.seen != (1 << DAYS) - 1 for r in rows)
    support = {}
    for n, label in enumerate(("none", "one", "two_plus")):
        cohort = [i for i, row in enumerate(rows) if min(row.support, 2) == n]
        support[label] = {
            "registrations": len(cohort),
            **{k: sum(bool(events[i][k]) for i in cohort) for k in events[0]},
        }
    entrants = [
        sum(r.lower & ((2 << d) - 1) == 1 << d for r in rows) for d in range(DAYS)
    ]
    require(sum(entrants) == counts["any"])
    orders = []
    for seed in range(ORDERS):
        order = list(range(len(rows)))
        if seed:
            order.sort(key=lambda i: sha(f"patience-v1/{month}/{seed}/{i + 1}"))
        orders.append(evaluate(rows, events, order))
    changes = {}
    for mode in ("pair", "marginal"):
        changes[mode] = {}
        for metric in (*events[0], "checks"):
            deltas = [r[mode][metric] - r["unseen"][metric] for r in orders]
            changes[mode][metric] = {
                "base": deltas[0],
                "min": min(deltas),
                "max": max(deltas),
                "wins": sum(d > 0 for d in deltas),
                "losses": sum(d < 0 for d in deltas),
            }
    return {
        "counts": counts,
        "support": support,
        "entrants": entrants,
        "changes": changes,
        "orders": orders,
    }


def build(panels):
    require(panels.keys() == PINS.keys())
    reference, decoded = [], {}
    for month, pin in PINS.items():
        panel = panels[month]
        rows, key = unpack(panel)
        decoded[month] = rows
        reference.append(
            [month, pin, {k: v for k, v in panel.items() if k != "flags"}, key]
        )
    digest = sha(json.dumps(reference, sort_keys=True))
    require(digest == DIGEST, digest)
    return {
        "source": "https://data.gov.my/data-catalogue/pricecatcher",
        "license": "CC BY 4.0",
        "pins": PINS,
        "size": SIZE,
        "cap": CAP,
        "days": DAYS,
        "digest": digest,
        "panels": panels,
        "results": {m: study(m, r) for m, r in decoded.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--write", action="store_true")
    flags.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if not args.write:
        saved = json.loads(OUT.read_text(), object_pairs_hook=unique)
        require(build(saved["panels"]) == saved)
    if args.write or args.replay:
        fresh = build({m: capture(m) for m in PINS})
        if args.write:
            OUT.write_text(json.dumps(fresh, indent=2) + "\n")
        else:
            # Equal decoded digest and all summaries even across zlib versions.
            require({**fresh, "panels": None} == {**saved, "panels": None})
    print("Patience history", DIGEST)


if __name__ == "__main__":
    main()

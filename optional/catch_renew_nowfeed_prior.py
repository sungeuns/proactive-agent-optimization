"""Noncommercial first-active PromoFull replay. No store, price or SKU is exported."""

import hashlib
import json
import sys
from collections import Counter
from datetime import date
from functools import lru_cache
from typing import NamedTuple

from . import catch_renew_rulerelay_prior as source
from . import lantern_catchup_panel as panel

ROOT = source.ROOT
FILE = ROOT / "results/catch-renew-nowfeed-prior.json"
FIELDS = (
    "clubid",
    "additionalrestrictions",
    "isweightedpromo",
    "minpurchaseamount",
    "additionaliscoupon",
    "groups",
    "promotionitems",
)


def need(ok):
    if not ok:
        raise ValueError("Unexpected retail history")


@lru_cache(maxsize=128)
def prices(columns):
    row = dict(zip(FIELDS, columns, strict=True))
    grouped = row["groups"] is not None
    items = {
        k: 0
        for k in source.CODE.findall(row["groups" if grouped else "promotionitems"])
        if k.strip("0")
    }
    try:
        digits = panel.folio.lines(row) if grouped else panel.flat(row)
    except (TypeError, ValueError, KeyError, AttributeError):
        return items, True
    for k, amounts in digits.items():
        if k in items and len(amounts) == 1:
            items[k] = next(iter(amounts))
    return items, False


class Items(dict):
    def add(self, row):
        k = row["chainid"], row["storeid"], row["promotionid"]
        if k not in self:
            self[k] = prices(tuple(row.get(c) for c in FIELDS))


class Notice(NamedTuple):
    code: str
    start: int
    end: int
    terms: bytes
    price: int


class Snapshot(NamedTuple):
    shops: set
    active: dict


def read(row, day, origin, known, seen):
    path, entry = row
    units = Items()
    real, offers, audit = source.archive.read(path, units)
    need(
        real.toordinal() == day
        and audit["sha256"] == entry["sha256"]
        and audit["bytes"] == entry["bytes"]
    )
    current = {}
    entrants = {}
    errors = 0
    for ident, offer in offers.items():
        start, end = offer.start.toordinal(), offer.end.toordinal()
        if day >= end:
            continue
        amounts, failed = units[ident]
        errors += failed
        store = ident[:2]
        for sku, price in amounts.items():
            key = store, sku
            q = Notice(ident[2], start, end, offer.terms, price)
            if day < start:
                known[key, q.code, start] = q
                continue
            current[key] = q if key not in current else None
            if start > origin:
                identity = (key, q.code, start)
                if identity not in seen:
                    seen.add(identity)
                    entrants[identity] = q
    return Snapshot({k[:2] for k in offers}, current), entrants, errors


def status(frame, key):
    if frame is None:
        return "no_day"
    if key[0] not in frame.shops:
        return "no_shop"
    if key not in frame.active:
        return "absent"
    if frame.active[key] is None:
        return "many"
    if not frame.active[key].price:
        return "unpriced"
    return "present"


def before(key, q, previous, older):
    tag = status(previous, key)
    if tag != "present":
        return tag
    prior = previous.active[key]
    if prior.price == q.price:
        return "same"
    if prior.price < q.price:
        return "up"
    if (
        status(older, key) == "present"
        and q.price <= older.active[key].price < prior.price
    ):
        return "reentry"
    return "down"


def after(key, q, frame):
    state = status(frame, key)
    if state != "present":
        return state
    other = frame.active[key]
    if (other.code, other.start) != (q.code, q.start):
        return "different"
    if other.price != q.price:
        return "price"
    if other.terms != q.terms:
        return "terms"
    if other.end != q.end:
        return "end"
    return "exact"


def extract(rows):
    files = {date.fromisoformat(meta["day"]).toordinal(): (p, meta) for p, meta in rows}
    first, last = min(files), max(files)
    need(len(files) == len(rows))
    known = {}
    seen = set()
    history = {}
    waiting = {}
    tally = Counter()
    traces = Counter()
    errors = 0
    for day in range(first, last + 4):
        frame = None
        if day in files:
            frame, added, bad = read(files[day], day, first, known, seen)
            errors += bad
            waiting[day] = []
            for identity, q in added.items():
                key, _, _ = identity
                announced = known.get(identity)
                kind = (
                    "none"
                    if announced is None
                    else "same"
                    if announced == q
                    else "edited"
                )
                multi = frame.active[key] is None
                tally[kind, int(multi), int(bool(q.price))] += 1
                if multi or not q.price:
                    continue
                previous = before(key, q, history.get(day - 1), history.get(day - 2))
                # Calendar coverage is used only for reporting right censoring.
                meta = (
                    kind,
                    min(day - q.start, 4),
                    min(q.end - day, 4),
                    min(last - day, 3),
                    previous,
                )
                waiting[day].append((key, q, meta, []))
            del added
        for lag in (1, 2, 3):
            for key, q, meta, track in waiting.get(day - lag, ()):
                track.append("outside" if day > last else after(key, q, frame))
                if lag == 3:
                    traces[(*meta, *track)] += 1
        history[day] = frame
        waiting.pop(day - 3, None)
        history.pop(day - 2, None)
    return {
        "invalid_groups": errors,
        "broad": [[*k, n] for k, n in sorted(tally.items())],
        "paths": [[*k, n] for k, n in sorted(traces.items())],
    }


def capture():
    blocks = {}
    original = source.frozen()
    need(source.manifest() == original["files"])
    for name, rows in source.files().items():
        print(name, flush=True, file=sys.stderr)
        blocks[name] = extract(rows)
        print(
            name,
            blocks[name]["invalid_groups"],
            blocks[name]["broad"],
            sum(x[-1] for x in blocks[name]["paths"]),
            flush=True,
            file=sys.stderr,
        )
    return {
        "blocks": blocks,
        "source": source.PIN,
        "credit": original["credit"]
        | {
            "changes": "Anonymous item-entry timing and delayed confirmation counts. Noncommercial research only."
        },
    }


MISSING = {"no_day", "no_shop", "absent", "unpriced", "many"}
DIFFERENT = {"different", "price", "terms", "end"}
KINDS = ("none", "same", "edited")
PIN = "9b28b033092aec02c07ddd50eb56b68134208b6359e831a2000e854728da0a0e"


def delay(paths, lag):
    """Keep ex ante expiry independent of whether another edition was received."""
    need(lag in {1, 2, 3})
    reasons = Counter()
    result = Counter(
        dict.fromkeys(
            (
                "total",
                "outside",
                "past_end",
                "unknown",
                "changed",
                "exact",
                "continuous",
                "after_gap",
                "after_change",
                "same_price",
            ),
            0,
        )
    )
    for row in paths:
        remaining = row[2]
        path = row[5 : 5 + lag]
        n = row[-1]
        mark = path[-1]
        reasons[mark] += n
        if lag < remaining and mark in {"exact", "terms", "end"}:
            result["same_price"] += n
        result["total"] += n
        if mark == "outside":
            result["outside"] += n
        elif remaining <= lag:
            need(mark != "exact")
            result["past_end"] += n
        elif mark in MISSING:
            result["unknown"] += n
        elif mark in DIFFERENT:
            result["changed"] += n
        else:
            need(mark == "exact")
            result["exact"] += n
            if DIFFERENT.intersection(path):
                result["after_change"] += n
            elif MISSING.intersection(path):
                result["after_gap"] += n
            else:
                result["continuous"] += n
    need(
        result["total"]
        == sum(
            result[k] for k in ("outside", "past_end", "unknown", "changed", "exact")
        )
    )
    need(
        result["exact"]
        == sum(result[k] for k in ("continuous", "after_gap", "after_change"))
    )
    return dict(result) | {"raw": dict(reasons)}


def detail(paths):
    previous = Counter()
    age = Counter()
    remaining = Counter()
    for _, days, left, _, mark, *_, n in paths:
        remaining[left] += n
        previous[mark] += n
        age[days] += n
    fixed = [row for row in paths if row[3] == 3]
    return {
        "strict": sum(age.values()),
        "previous": dict(previous),
        "age": dict(age),
        "remaining": dict(remaining),
        "delays": [delay(paths, i) for i in (1, 2, 3)],
        "fixed": [delay(fixed, i) for i in (1, 2, 3)],
    }


def summarize(data):
    original = source.frozen()
    need(data["source"] == source.PIN and source.manifest() == original["files"])
    need(set(data["blocks"]) == set(source.BLOCKS))
    results = {}
    for name in source.BLOCKS:
        block = data["blocks"][name]
        paths = block["paths"]
        need(block["invalid_groups"] == 0)
        broad = Counter()
        overlap = Counter()
        expected = Counter()
        strict = Counter()
        for kind, multi, priced, n in block["broad"]:
            need(
                kind in KINDS
                and multi in (0, 1)
                and priced in (0, 1)
                and type(n) is int
                and n > 0
            )
            broad[kind] += n
            if multi:
                overlap[kind] += n
            elif priced:
                expected[kind] += n
        _, total, advance = original["blocks"][name]["future"]
        need(sum(broad.values()) == total and broad["none"] == total - advance)
        for kind, age, remaining, available, old, a, b, c, n in paths:
            need(
                kind in KINDS
                and age in range(5)
                and remaining in range(1, 5)
                and available in range(4)
            )
            need(
                old in MISSING | {"up", "down", "same", "reentry"}
                and type(n) is int
                and n > 0
            )
            for lag, x in enumerate((a, b, c), 1):
                need(x in MISSING | DIFFERENT | {"outside", "exact"})
                need((x == "outside") == (lag > available))
                need(x != "exact" or lag < remaining)
            strict[kind] += n
        need(strict == expected)
        groups = {}
        for kind in KINDS:
            if broad[kind]:
                groups[kind] = {
                    "all": broad[kind],
                    "overlap": overlap[kind],
                    "unpriced_single": broad[kind] - overlap[kind] - strict[kind],
                } | detail([r for r in paths if r[0] == kind])
        results[name] = groups
    return results


def frozen():
    raw = FILE.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    data = frozen()
    if sys.argv[1:]:
        need(data == capture())
    print(json.dumps(summarize(data), sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()

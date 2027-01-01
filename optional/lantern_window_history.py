"""Offline SKU change counts on real PromoFull snapshots with a modeled page limit."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_history as source
from . import shift_history as h
from .fold import digest

OUT = h.ROOT / "results/measured/lantern-window-history.json"
PLAN = h.ROOT / "research/lantern-window-history-plan.ko.md"
PIN = "256862c9822819846b8af6b22cb3f97d3f78eb39ab51ecab20c8751287a9d171"
SCOPES = ("new_link", "links", "direct", "change", "rewrite")
CAPS = (99, 100, 200, 300, 500, 1000)
FIELDS = (
    "before",
    "after",
    "appear",
    "absent",
    "revise",
    "new_link",
    "clock_only",
    "max_same_second",
    "links",
    "direct",
)
AUDIT = (
    "valid",
    "active",
    "unparsed",
    "branches",
    "with_time",
    "same_day",
    "older",
    "later",
    "ambiguous_clock",
)


def sources():
    paths = [
        PLAN,
        PLAN.with_name("lantern-window-history-follow-plan.ko.md"),
        h.OUT,
        source.OUT,
        *(Path(m.__file__) for m in (source, h, h.a, h.a.c, h.a.h)),
    ]
    return {p.name: digest(p) for p in paths}


def read(path, ref):
    day = date.fromisoformat(ref["day"])
    snap = h.a.Snapshot(day)
    rows = {}
    clocks = defaultdict(set)
    old = csv.field_size_limit(32_000_000)
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in h.a.c.restore(csv.DictReader(f)):
                m = h.a.h.PATTERN.fullmatch(row.pop("file_name"))
                require(m)
                if date.fromisoformat(m[3]) != day:
                    continue
                snap.add(row.copy(), m)
                key = (row["chainid"], row["storeid"], row["promotionid"])
                if key[:2] != m.group(1, 2) or not key[0].strip("0"):
                    continue
                rows.setdefault(key, row.get("groups", row.get("promotionitems", "")))
                for name in ("promotionupdatetime", "promotionupdatedate"):
                    if row.get(name, "").startswith("20"):
                        stamp = datetime.fromisoformat(row[name])
                        require(stamp.tzinfo is None)
                        clocks[key].add(stamp)
    finally:
        csv.field_size_limit(old)
    result = {}
    audit = Counter(dict.fromkeys(AUDIT, 0))
    cache = {}
    for key, offer in snap.offers.items():
        if key in snap.blocked:
            continue
        audit["valid"] += 1
        if not offer.start <= day < offer.end:
            continue
        audit["active"] += 1
        branch = result.setdefault(key[:2], {})
        raw = rows[key]
        if raw not in cache:
            cache[raw] = source.decode(raw)
        parsed = cache[raw]
        if not parsed:
            audit["unparsed"] += 1
            continue
        stamp = None
        if len(clocks[key]) == 1:
            (stamp,) = clocks[key]
            audit["with_time"] += 1
            audit[
                "same_day"
                if stamp.date() == day
                else "older"
                if stamp.date() < day
                else "later"
            ] += 1
        elif clocks[key]:
            audit["ambiguous_clock"] += 1
        direct = defaultdict(set)
        for entry in parsed[2]:
            direct[entry.code].add((parsed[0], entry.qty, entry.amount, entry.kind))
        for code, terms in direct.items():
            branch.setdefault(code, {})[key[2]] = (
                offer,
                stamp,
                (offer.start, offer.end, frozenset(terms)),
            )
    audit["branches"] = len(result)
    require(audit["valid"] == ref["valid"])
    return day, result, audit


def delta(before, after, day):
    revised = added = only_stamp = 0
    links = direct = len(before.keys() - after.keys())
    buckets = defaultdict(set)
    for sku, items in after.items():
        prior = before.get(sku, {})
        if items == prior:
            continue
        added += bool(items.keys() - prior.keys())
        changed = items.keys() != prior.keys() or any(
            prior[k][0] != v[0] for k, v in items.items()
        )
        if not changed:
            only_stamp += 1
            continue
        revised += bool(prior)
        links += items.keys() != prior.keys()
        direct += items.keys() != prior.keys() or any(
            prior[k][2] != v[2] for k, v in items.items()
        )
        for key, (offer, stamp, _) in items.items():
            if key in prior and prior[key][0] == offer:
                continue
            if stamp is not None and stamp.date() == day:
                buckets[stamp.replace(microsecond=0)].add(sku)
    return [
        len(before),
        len(after),
        len(after.keys() - before.keys()),
        len(before.keys() - after.keys()),
        revised,
        added,
        only_stamp,
        max(map(len, buckets.values()), default=0),
        links,
        direct,
    ]


def sizes(row):
    a, b, x, y, z, added, clock, peak, links, direct = row
    require(all(type(n) is int and n >= 0 for n in row))
    require(a - y == b - x >= z + clock and x <= added <= x + z and peak <= x + z)
    change = x + y + z
    require(added + y <= links <= direct <= change)
    return (added, links, direct, change, change + clock)


def pages(seq, limit, fresh):
    pairs = list(zip(seq, fresh, strict=True))
    require(all(0 <= a <= n for n, a in pairs))
    misses = [n for n in seq if n > limit]
    return {
        "overflow": len(misses),
        "held": sum(misses),
        "new_held": sum(a for n, a in pairs if n > limit),
        "new_outside_min": sum(max(0, a - limit) for n, a in pairs),
        "new_outside_max": sum(min(a, max(0, n - limit)) for n, a in pairs),
        "outside": sum(n - limit for n in misses),
        "calls": sum(
            min(max(1, (n + 99) // 100), max(1, (limit + 99) // 100)) for n in seq
        ),
    }


def summary(records):
    result = {}
    fresh = [sizes(row)[0] for row in records]
    for i, name in enumerate(SCOPES):
        seq = [sizes(row)[i] for row in records]
        result[name] = {
            "windows": len(seq),
            "empty": seq.count(0),
            "total": sum(seq),
            "peak": max(seq, default=0),
            "pages": sum(max(1, (n + 99) // 100) for n in seq),
            "limits": {str(limit): pages(seq, limit, fresh) for limit in CAPS},
        }
    return result


def gather():
    ref = h.verify(json.loads(h.OUT.read_bytes(), object_pairs_hook=unique))["sellers"]
    sellers = {}
    for seller in h.SELLERS:
        files = ref[seller]["files"]
        chosen = {}
        for v in h.VERSIONS:
            name = f"{seller}-{v}.csv"
            require(digest(h.FOLDER / name) == files[name]["sha256"])
            chosen[files[name]["day"]] = name
        prior = last = None
        audit = {}
        windows = {}
        for stamp, name in sorted(chosen.items()):
            day, mapping, meta = read(h.FOLDER / name, files[name])
            audit[stamp] = meta
            if prior is not None and (day - last).days == 1:
                windows[stamp] = sorted(
                    delta(prior[b], mapping[b], day)
                    for b in prior.keys() & mapping.keys()
                )
            prior, last = mapping, day
        sellers[seller] = {
            "audit": audit,
            "windows": windows,
            "scores": summary(flat(windows)),
        }
    return {
        "fields": list(FIELDS),
        "license": "CC BY-NC-SA 3.0 IGO",
        "sources": sources(),
        "sellers": sellers,
        "combined": summary([r for d in sellers.values() for r in flat(d["windows"])]),
    }


def flat(windows):
    return [row for rows in windows.values() for row in rows]


def check(data):
    require(data["license"] == "CC BY-NC-SA 3.0 IGO" and data["fields"] == list(FIELDS))
    require(data["sources"] == sources() and set(data["sellers"]) == set(h.SELLERS))
    ref = source.load()["sellers"]
    manifest = h.verify(json.loads(h.OUT.read_bytes(), object_pairs_hook=unique))[
        "sellers"
    ]
    all_rows = []
    for key, d in data["sellers"].items():
        meta = {v["day"]: v for _, v in sorted(manifest[key]["files"].items())}
        require(set(d["audit"]) == set(meta))
        clocks = Counter()
        expected = set()
        previous = None
        for stamp, entry in sorted(d["audit"].items()):
            require(
                set(entry) == set(AUDIT)
                and all(type(v) is int and v >= 0 for v in entry.values())
            )
            clocks.update(entry)
            require(
                entry["valid"]
                == meta[stamp]["valid"]
                >= entry["active"]
                >= entry["branches"]
                > 0
            )
            require(
                entry["same_day"] + entry["older"] + entry["later"]
                == entry["with_time"]
                <= entry["active"] - entry["ambiguous_clock"] - entry["unparsed"]
            )
            if (
                previous
                and (date.fromisoformat(stamp) - date.fromisoformat(previous)).days == 1
            ):
                expected.add(stamp)
                rows = d["windows"][stamp]
                require(
                    rows == sorted(rows)
                    and len(rows)
                    <= min(entry["branches"], d["audit"][previous]["branches"])
                )
            previous = stamp
        require(set(d["windows"]) == expected)
        require(
            clocks["active"] == ref[key]["audit"]["live"]
            and clocks["unparsed"] == ref[key]["audit"]["unparsed"]
        )
        rows = flat(d["windows"])
        require(summary(rows) == d["scores"])
        all_rows.extend(rows)
    require(summary(all_rows) == data["combined"])
    return data


def load():
    require(digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    data = load()
    if args.replay:
        require(check(gather()) == data)
    for name in SCOPES:
        result = data["combined"][name]
        p = result["limits"]["100"]
        print(
            name,
            p["overflow"],
            "/",
            result["windows"],
            "windows over 100,",
            p["new_held"],
            "new associations affected",
        )


if __name__ == "__main__":
    main()

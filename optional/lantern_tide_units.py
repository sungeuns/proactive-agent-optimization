"""Separate how many new products were listed from the advertised unit minimum."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import lantern_tide_history as h

OUT = h.OUT.with_name("lantern-tide-units.json")
PIN = "b1ea6166a44113bba7d0b26217b1092a7f91d283dc6b6ec05bb208a8774ff158"
FIELDS = (
    "size",
    "item",
    "offer",
    "weighted",
    "cap",
    "cap_through_four",
    "minimum_distinct_marker",
)
BANDS = (
    "1",
    "2",
    "3",
    "4",
    "5-9",
    "10+",
    "below_one",
    "fraction_above_one",
    "zero",
    "blank",
    "absent",
    "other",
)
QUANTITIES = (1, 2, 3, 4)
MISSING = ("absent", "blank")
DECISIONS = ("below", "equal", "above", "over_cap", "unknown")


def sources():
    return {
        p.name: h.r.w.digest(p)
        for p in (h.OUT, Path(h.__file__), Path(h.source.__file__))
    }


def band(value):
    n = h.source.numeric(value)
    if n is None:
        return h.source.category(value)
    if not n:
        return "zero"
    if n < 1:
        return "below_one"
    if n != n.to_integral_value():
        return "fraction_above_one"
    return str(int(n)) if n <= 4 else "5-9" if n < 10 else "10+"


def coarse(label):
    if label == "1":
        return "one"
    if label == "below_one":
        return "fraction"
    return label if label in (*MISSING, "zero", "other") else "multi"


def scope(row):
    item, offer = row[1:3]
    if item in MISSING:
        return "offer" if offer not in MISSING else "missing"
    return "item" if offer in MISSING else "both"


def decision(row, n):
    require(type(n) is int and n in QUANTITIES)
    kind = scope(row)
    if kind not in ("item", "offer") or row[3] not in ("0", "absent", "blank"):
        return "unknown"
    lower = row[1] if kind == "item" else row[2]
    if lower not in BANDS[:6] or row[4] == "other":
        return "unknown"
    if row[4] == "positive" and n > row[5]:
        return "over_cap"
    if lower in ("5-9", "10+") or n < int(lower):
        return "below"
    return "equal" if n == int(lower) else "above"


def unit_row(track, raw):
    item = json.loads(track.terms[1], object_pairs_hook=unique)
    label = band(item.get("minqty"))
    parsed = h.source.decode(raw.get("groups", raw.get("promotionitems")))
    require(
        parsed and all(e.qty == h.source.numeric(item.get("minqty")) for e in parsed[2])
    )
    cap = item.get("maxqty", raw.get("maxqty"))
    value = h.source.numeric(cap)
    through = sum(value >= n for n in QUANTITIES) if value else 0
    other = raw.get("minnoofitemoffered", raw.get("minnoofitemofered"))
    return [
        len(track.codes),
        label,
        band(raw.get("minqty")),
        track.row[h.FIELDS.index("weighted")],
        h.source.category(cap),
        through,
        band(other),
    ]


def summarize(rows):
    by_scope = defaultdict(list)
    counts = defaultdict(list)
    for row in rows:
        kind = scope(row)
        by_scope[kind].append(row)
        counts[str(row[0])].append(row)

    def tab(items, index):
        return {
            key: pair([r for r in items if r[index] == key])
            for key in sorted({r[index] for r in items})
        }

    def pair(items):
        return [len(items), sum(r[0] for r in items)]

    def compare(items):
        return {
            str(n): {
                status: pair([r for r in items if decision(r, n) == status])
                for status in DECISIONS
            }
            for n in QUANTITIES
        }

    result = {
        "cohort": pair(rows),
        "tables": {
            name: tab(rows, FIELDS.index(name))
            for name in ("item", "offer", "weighted", "cap", "minimum_distinct_marker")
        },
        "requests": compare(rows),
        "scopes": {},
    }
    for kind, items in by_scope.items():
        index = 1 if kind == "item" else 2
        result["scopes"][kind] = {
            "total": pair(items),
            "requests": compare(items),
            "by_size": {
                s: tab([r for r in group if scope(r) == kind], index)
                for s, group in counts.items()
            },
        }
    return result


def summaries(sellers):
    sets = {
        k: [r for group in days.values() for r in group] for k, days in sellers.items()
    }
    sets["combined"] = [r for rows in sets.values() for r in rows]
    return {k: summarize(rows) for k, rows in sets.items()}


def gather():
    prior = h.load()
    manifest = h.r.w.h.verify(
        json.loads(h.r.w.h.OUT.read_bytes(), object_pairs_hook=unique)
    )["sellers"]
    sellers = {}
    original = h.start_tracks

    def capture(branch, old, now, bodies):
        for group in original(branch, old, now, bodies):
            rows[str(now.day)].append(unit_row(group, bodies[group.pid][2]))
            yield group

    with patch.object(h, "start_tracks", capture):
        for seller in h.r.w.h.SELLERS:
            rows = defaultdict(list)
            require(
                h.replay(seller, manifest[seller]["files"]) == prior["sellers"][seller]
            )
            sellers[seller] = {d: sorted(items) for d, items in rows.items()}
    return {
        "sources": sources(),
        "license": prior["license"],
        "fields": list(FIELDS),
        "counts": ["groups", "candidates"],
        "sellers": sellers,
        "summary": summaries(sellers),
    }


def verify_row(row):
    n, item, offer, weighted, cap, through, other = row
    require(type(n) is int and n in (2, 3, 4))
    require(all(label in BANDS for label in (item, offer, other)))
    require(weighted in ("0", "1", "absent", "blank"))
    require(cap in h.source.CATEGORIES)
    require(
        type(through) is int
        and 0 <= through <= 4
        and (not through or cap == "positive")
    )
    return [n, coarse(item), coarse(offer), weighted, cap]


def check(data):
    prior = h.load()
    require(data["sources"] == sources() and data["license"] == prior["license"])
    require(
        data["fields"] == list(FIELDS) and data["counts"] == ["groups", "candidates"]
    )
    sellers = data["sellers"]
    require(sellers.keys() == prior["sellers"].keys())
    keys = ("size", "item_min_qty", "offer_min_qty", "weighted", "max_qty")
    for seller, days in sellers.items():
        known = prior["sellers"][seller]
        require(days.keys() == known.keys())
        for stamp, rows in days.items():
            require(rows == sorted(rows))
            expected = sorted(
                [r[h.FIELDS.index(k)] for k in keys] for r in known[stamp]
            )
            require(sorted(map(verify_row, rows)) == expected)
    require(data["summary"] == summaries(sellers))
    return data


def load():
    require(h.r.w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(check(gather()) == data)
    blocks = data["summary"]["combined"]
    print("groups, candidates", blocks["cohort"])
    for field in ("item", "offer"):
        print(field, blocks["tables"][field])
    for n, counts in blocks["requests"].items():
        print("units", n, "arithmetic only", counts)


if __name__ == "__main__":
    main()

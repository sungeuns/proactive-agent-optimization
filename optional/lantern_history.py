"""Audit explicit quantity and condition markers, without reconstructing checkout prices."""

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

from tools.sale_times import require, unique

from . import shift_history as h
from .fold import digest

OUT = h.OUT.with_name("lantern-history.json")
PLAN = h.PLAN.with_name("lantern-history-plan.ko.md")
PIN = "7888c3464b6447059b56851642af7ab0bbfed15ecaaef00d8522a62618b5e3da"
MISSING = ("", "''", "NO_BODY")
FIELDS = ("club", "coupon", "redemption", "minimum", "restrictions", "top_min_qty")
CATEGORIES = ("absent", "blank", "zero", "positive", "other")
PRODUCTS = (
    "products",
    "one_only",
    "multi_only",
    "both",
    "exact_qty_overlap",
    "lower_multi",
    "comparable",
    "comparable_lower",
    "amounts_with_other_signals",
    "minimum_on_one",
    "limit_on_one",
    "positive_on_one",
    "only_positive_on_one",
    "one_conflicts",
)
SHIFTS = (
    "pairs",
    "one_before",
    "one_after",
    "lost",
    "gained",
    "same_min",
    "same_min_lost",
    "same_min_gained",
    "drop",
    "drop_one_before",
    "drop_only_multi",
    "drop_only_multi_after_one",
    "drop_single_both",
    "drop_single_falls",
)
SEEN = (
    "valid",
    "live",
    "dated_rows",
    "invalid_start",
    "invalid_end",
    "invalid_both",
    "empty_start",
    "empty_end",
    "unparsed",
    "item_rows",
    "group_rows",
    "group_numeric",
    "group_multiple_codes",
    "group_multi_qty",
    "group_one_qty",
    "group_other_qty",
    "item_refs",
    "without_amount",
    "amount_one",
    "amount_multi",
    "amount_unknown",
    "amount_other",
    "group_overlaps_one",
    "group_lower_than_one",
    "group_code_days",
    "group_no_one",
    "group_one_no_one",
)


class Entry(NamedTuple):
    code: str
    amount: Decimal | None
    qty: Decimal | None
    kind: tuple


def numeric(v):
    if not isinstance(v, str) or re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", v) is None:
        return None
    return Decimal(v)


def category(v):
    if v is None:
        return "absent"
    if v in MISSING:
        return "blank"
    n = numeric(v)
    if n is None:
        return "other"
    return "positive" if n else "zero"


def nested(row, container, name):
    v = row.get(name)
    if v not in (None, *MISSING):
        return v
    raw = row.get(container)
    if raw in (None, *MISSING):
        return v
    try:
        obj = json.loads(raw, object_pairs_hook=unique)
    except ValueError:
        return "unparsed"
    return obj.get(name, v) if isinstance(obj, dict) else "unparsed"


def conditions(row, minimum):
    return tuple(
        category(v)
        for v in (
            nested(row, "clubs", "clubid"),
            nested(row, "additionalrestrictions", "additionaliscoupon"),
            row.get("redemptionlimit"),
            minimum if minimum is not None else row.get("minpurchaseamount"),
            row.get("additionalrestrictions"),
            row.get("minqty"),
        )
    )


def decode(raw):
    try:
        body = json.loads(raw, object_pairs_hook=unique)
        group = body.get("group", body)
        items = group.get("promotionitems", group)
        field = "promotionitem" if "promotionitem" in items else "item"
        block = items[field]
        if not isinstance(block, list):
            block = [block]
        decoded = []
        for i in block:
            code = i["itemcode"]
            if not isinstance(code, str) or not code.isdecimal():
                return None
            kind = tuple(
                i.get(k, "") for k in ("itemtype", "rewardtype", "bisweighted")
            )
            if not all(isinstance(v, str) for v in kind):
                return None
            decoded.append(
                Entry(
                    code,
                    numeric(i.get("discountedprice")),
                    numeric(i.get("minqty")),
                    kind,
                )
            )
        if not decoded:
            return None
        return field, group.get("minpurchaseamount"), decoded
    except (ValueError, AttributeError, TypeError, KeyError):
        return None


def empty():
    return Counter(dict.fromkeys(PRODUCTS, 0))


def assess(entries):
    c = empty()
    c["products"] = 1
    one, multi = defaultdict(set), defaultdict(set)
    signatures = defaultdict(set)
    for e, s in entries:
        if e.qty == 1:
            one[e.kind].add(e.amount)
            signatures[e.amount].add(s)
        else:
            require(e.qty > 1)
            multi[e.kind].add(e.amount)
    if one:
        flags = [s for sets in signatures.values() for s in sets]
        c["minimum_on_one"] = int(any(f[3] == "positive" for f in flags))
        c["limit_on_one"] = int(any(f[2] == "positive" for f in flags))
        positive = [("positive" in f[:4]) for f in flags]
        c["positive_on_one"] = int(any(positive))
        c["only_positive_on_one"] = int(all(positive))
        c["amounts_with_other_signals"] = int(
            any(len(v) > 1 for v in signatures.values())
        )
        c["one_conflicts"] = int(len(signatures) > 1)
    if one and multi:
        c["both"] = 1
        single = set.union(*one.values())
        many = set.union(*multi.values())
        c["lower_multi"] = int(min(many) < min(single))
        c["exact_qty_overlap"] = int(bool(many & single))
        shared = one.keys() & multi.keys()
        c["comparable"] = int(bool(shared))
        c["comparable_lower"] = int(any(min(multi[k]) < min(one[k]) for k in shared))
    else:
        c["one_only" if one else "multi_only"] = 1
    return c


def compare(before, current):
    amounts = Counter(dict.fromkeys(SHIFTS, 0))
    for k in before.keys() & current.keys():
        a, one = before[k]
        b, next_one = current[k]
        lost = one is not None and next_one is None
        gained = one is None and next_one is not None
        amounts["pairs"] += 1
        amounts["one_before"] += one is not None
        amounts["one_after"] += next_one is not None
        amounts["lost"] += lost
        amounts["gained"] += gained
        if a == b:
            amounts["same_min"] += 1
            amounts["same_min_lost"] += lost
            amounts["same_min_gained"] += gained
        if b < a:
            amounts["drop"] += 1
            amounts["drop_one_before"] += one is not None
            amounts["drop_only_multi"] += next_one is None or b < next_one
            amounts["drop_only_multi_after_one"] += one is not None and (
                next_one is None or b < next_one
            )
            if one is not None and next_one is not None:
                amounts["drop_single_both"] += 1
                amounts["drop_single_falls"] += next_one < one
    return amounts


def summarize(records, seen, series=None, day=None):
    audit = Counter(dict.fromkeys(SEEN, 0))
    col = {k: Counter(dict.fromkeys(CATEGORIES, 0)) for k in FIELDS}
    by_code = defaultdict(list)
    broad = defaultdict(set)
    cache = {}
    for key, row in records:
        audit["live"] += 1
        raw = row.get("groups", row.get("promotionitems", ""))
        if raw not in cache:
            cache[raw] = decode(raw)
        values = cache[raw]
        signals = conditions(row, values[1] if values else None)
        for k, sig in zip(FIELDS, signals, strict=True):
            col[k][sig] += 1
        if not values:
            audit["unparsed"] += 1
            continue
        structure, _, entries = values
        if structure == "item":
            audit["group_rows"] += 1
            amount = numeric(row.get("discountedprice"))
            if amount:
                audit["group_numeric"] += 1
                qty = numeric(row.get("minqty"))
                audit[
                    "group_multi_qty"
                    if qty and qty > 1
                    else "group_one_qty"
                    if qty == 1
                    else "group_other_qty"
                ] += 1
                audit["group_multiple_codes"] += int(len({x.code for x in entries}) > 1)
                for x in entries:
                    broad[key[:2], x.code].add((amount, qty))
            continue
        audit["item_rows"] += 1
        for e in entries:
            audit["item_refs"] += 1
            if not e.amount:
                audit["without_amount"] += 1
            elif e.qty is None:
                audit["amount_unknown"] += 1
            elif e.qty < 1:
                audit["amount_other"] += 1
            else:
                audit["amount_one" if e.qty == 1 else "amount_multi"] += 1
                by_code[key[:2], e.code].append((e, signals))
    daily, first = empty(), empty()
    for k, rows in by_code.items():
        x = assess(rows)
        daily.update(x)
        if k not in seen:
            first.update(x)
            seen.add(k)
    for k, marks in broad.items():
        audit["group_code_days"] += 1
        single = [e.amount for e, _ in by_code.get(k, []) if e.qty == 1]
        if not single:
            audit["group_no_one"] += 1
            audit["group_one_no_one"] += int(any(q == 1 for _, q in marks))
        else:
            audit["group_overlaps_one"] += 1
            audit["group_lower_than_one"] += int(min(a for a, _ in marks) < min(single))
    # Follow-up after the same-day audit. Match just the preceding calendar day.
    shifts = compare({}, {})
    if series is not None:
        current = {
            k: (
                min(e.amount for e, _ in rows),
                min((e.amount for e, _ in rows if e.qty == 1), default=None),
            )
            for k, rows in by_code.items()
        }
        if series and (day - series["day"]).days == 1:
            shifts = compare(series["prices"], current)
        series.update(day=day, prices=current)
    return {
        "audit": audit,
        "fields": col,
        "daily": daily,
        "first": first,
        "shifts": shifts,
    }


def read(path, ref, seen, series):
    require(digest(path) == ref["sha256"])
    day = date.fromisoformat(ref["day"])
    snap = h.a.Snapshot(day)
    records = {}
    raw = Counter()
    top = None
    old = csv.field_size_limit(32_000_000)
    try:
        with path.open(encoding="utf-8-sig", newline="") as source:
            for row in h.a.c.restore(csv.DictReader(source)):
                m = h.a.h.PATTERN.fullmatch(row.pop("file_name"))
                require(m)
                current = date.fromisoformat(m[3])
                if top is None or current > top:
                    top = current
                if current != day:
                    continue
                raw["dated_rows"] += 1
                dates = [
                    row.get(
                        "promotion" + k + "datetime",
                        row.get("promotion" + k + "date", ""),
                    )
                    for k in ("start", "end")
                ]
                invalid = []
                for k, v in zip(("start", "end"), dates, strict=True):
                    raw["empty_" + k] += int(v in MISSING)
                    invalid.append(not v.startswith("20"))
                    raw["invalid_" + k] += int(invalid[-1])
                raw["invalid_both"] += int(all(invalid))
                snap.add(row.copy(), m)
                key = row["chainid"], row["storeid"], row["promotionid"]
                if key[:2] == m.group(1, 2) and key[0].strip("0"):
                    records.setdefault(key, row)
    finally:
        csv.field_size_limit(old)
    clean = {k: offer for k, offer in snap.offers.items() if k not in snap.blocked}
    require(
        top == day
        and len(clean) == ref["valid"]
        and raw["dated_rows"] == ref["days"][str(day)]
    )
    result = summarize(
        (
            (k, records[k])
            for k, offer in clean.items()
            if offer.start <= day < offer.end
        ),
        seen,
        series,
        day,
    )
    result["audit"].update(raw)
    result["audit"]["valid"] = len(clean)
    return result


def merge(series):
    result = summarize([], set())
    for observation in series:
        for k in ("audit", "daily", "first", "shifts"):
            result[k].update(observation[k])
        for k, c in observation["fields"].items():
            result["fields"][k].update(c)
    return result


def sources():
    return {
        p.name: digest(p)
        for p in [PLAN, h.OUT, *(Path(m.__file__) for m in (h, h.a, h.a.c, h.a.h))]
    }


def gather():
    ref = h.verify(json.loads(h.OUT.read_bytes(), object_pairs_hook=unique))["sellers"]
    sellers = {}
    for seller in h.SELLERS:
        files = ref[seller]["files"]
        chosen = {}
        for v in h.VERSIONS:
            name = f"{seller}-{v}.csv"
            day = files[name]["day"]
            chosen[day] = name
            require(digest(h.FOLDER / name) == files[name]["sha256"])
        seen = set()
        series = {}
        sellers[seller] = merge(
            read(h.FOLDER / name, files[name], seen, series)
            for day, name in sorted(chosen.items())
        )
    return {
        "sources": sources(),
        "sellers": sellers,
        "combined": merge(sellers.values()),
    }


def check(data):
    require(data["sources"] == sources() and set(data["sellers"]) == set(h.SELLERS))
    reference = h.verify(json.loads(h.OUT.read_bytes(), object_pairs_hook=unique))[
        "sellers"
    ]
    for name, seller in data["sellers"].items():
        files = reference[name]["files"]
        dates = {v["day"]: v for _, v in sorted(files.items())}
        require(seller["audit"]["valid"] == sum(v["valid"] for v in dates.values()))
        require(
            seller["audit"]["dated_rows"] == sum(v["days"][d] for d, v in dates.items())
        )
    for c in [*data["sellers"].values(), data["combined"]]:
        a, s = c["audit"], c["shifts"]
        require(set(a) == set(SEEN) and set(s) == set(SHIFTS))
        require(set(c["fields"]) == set(FIELDS))
        for k in FIELDS:
            distribution = c["fields"][k]
            require(
                set(distribution) == set(CATEGORIES)
                and sum(distribution.values()) == a["live"]
            )
        for values in [a, s, c["first"], c["daily"], *c["fields"].values()]:
            require(all(type(v) is int and v >= 0 for v in values.values()))
        require(
            a["dated_rows"]
            >= a["valid"]
            >= a["live"]
            == a["item_rows"] + a["group_rows"] + a["unparsed"]
        )
        require(
            a["group_rows"]
            >= a["group_numeric"]
            == a["group_multi_qty"] + a["group_one_qty"] + a["group_other_qty"]
        )
        require(
            a["item_refs"]
            == sum(
                a[k]
                for k in (
                    "without_amount",
                    "amount_one",
                    "amount_multi",
                    "amount_other",
                    "amount_unknown",
                )
            )
        )
        require(a["group_code_days"] == a["group_no_one"] + a["group_overlaps_one"])
        require(
            a["group_one_no_one"] <= a["group_no_one"]
            and a["group_lower_than_one"] <= a["group_overlaps_one"]
        )
        for key in ("first", "daily"):
            m = c[key]
            require(set(m) == set(PRODUCTS))
            require(m["products"] == m["one_only"] + m["both"] + m["multi_only"])
            require(m["comparable_lower"] <= m["comparable"] <= m["both"])
            require(
                m["exact_qty_overlap"] <= m["both"] and m["lower_multi"] <= m["both"]
            )
            require(
                m["only_positive_on_one"]
                <= m["positive_on_one"]
                <= m["one_only"] + m["both"]
            )
        require(all(c["first"][k] <= c["daily"][k] for k in PRODUCTS))
        require(s["pairs"] <= c["daily"]["products"] - c["first"]["products"])
        require(s["one_before"] - s["lost"] == s["one_after"] - s["gained"] >= 0)
        require(
            s["same_min_lost"] + s["same_min_gained"]
            <= s["same_min"]
            <= s["pairs"] - s["drop"]
        )
        require(s["drop_only_multi_after_one"] <= s["drop_one_before"] <= s["drop"])
        require(s["drop_only_multi_after_one"] <= s["drop_only_multi"] <= s["drop"])
        require(s["drop_single_falls"] <= s["drop_single_both"] <= s["drop"])
    require(data["combined"] == merge(data["sellers"].values()))
    return data


def load():
    require(digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(check(gather()) == data)
    m = data["combined"]
    print(
        "Observed product-days with minimum over one only:",
        m["daily"]["multi_only"],
        "/",
        m["daily"]["products"],
    )
    print(
        "Next-day lower figures shown only with minimum quantity over one:",
        m["shifts"]["drop_only_multi"],
        "/",
        m["shifts"]["drop"],
    )


if __name__ == "__main__":
    main()

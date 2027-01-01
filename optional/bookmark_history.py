"""Aggregate identity conflicts in archived product markup, with no network or identifier export."""

import argparse
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from tools.sale_times import require, unique

from . import market_sample as source
from .fold import digest

OUT = source.REPORT.with_name("bookmark-history.json")
PLAN = source.ROOT / "research/bookmark-history-plan.ko.md"
PIN = "99f981f90097f9e993b74e535f8d81b5bc8b84f3dd5eeabf0847f25f4c474451"
ARCHIVE = "ce08a3f433ec4687841bd61a8827b3f627a4ac7f84d4e2b033ee71dea234afc9"
PREDICATES = {
    f"<{proto}://schema.org/{term}>".encode(): term
    for proto in ("http", "https")
    for term in (
        "offers",
        "sku",
        "price",
        "priceCurrency",
        "availability",
        "url",
        "productID",
    )
}
COMMON = ("sku", "origin_sku", "page_path", "page", "page_sku")
LINK = ("link_path", "link", "link_sku")
NUMBER = ("number", "origin_number", "page_number", "page_number_sku")
SETS = {
    "page": COMMON,
    "link": COMMON + LINK,
    "number": COMMON + NUMBER,
    "both": COMMON + LINK + NUMBER + ("link_number", "link_number_sku"),
}
CUTS = (5, 10, 20)


class Record(NamedTuple):
    origin: tuple
    page: tuple
    link: tuple | None
    sku: bytes
    number: bytes | None
    currency: bytes
    price: Decimal
    active: bool


def single(values):
    return next(iter(values)) if len(values) == 1 else None


def value(raw):
    if raw is None:
        return None
    if raw.startswith(b"<") and raw.endswith(b">"):
        return raw[1:-1]
    m = re.fullmatch(rb'"([^"\\\r\n]+)"(?:@[a-zA-Z-]+|\^\^<[^>]+>)?', raw)
    return m[1] if m and m[1] == m[1].strip() else None


def address(raw):
    if raw is None or any(c <= 32 or c == 92 for c in raw):
        return None
    try:
        u = urlsplit(raw.decode())
        if (
            u.scheme not in ("http", "https")
            or not u.hostname
            or u.username is not None
        ):
            return None
        port = u.port if u.port is not None else (80 if u.scheme == "http" else 443)
        return ((u.scheme, u.hostname, port), u.path, u.query, u.fragment)
    except (ValueError, UnicodeError):
        return None


def declarations(fields):
    price = value(single(fields["price"]))
    code = value(single(fields["priceCurrency"]))
    availability = value(single(fields["availability"]))
    stock = re.fullmatch(
        rb"https?://schema\.org/(InStock|OutOfStock)", availability or b""
    )
    if (
        not stock
        or not re.fullmatch(rb"[A-Z]{3}", code or b"")
        or not re.fullmatch(rb"[0-9]{1,15}(?:\.[0-9]{1,6})?", price or b"")
    ):
        return None
    number = Decimal(price.decode())
    if not number:
        return None
    return number, code, stock[1] == b"InStock"


def page(graph, rows):
    nodes = defaultdict(lambda: defaultdict(set))
    products = set()
    offers = set()
    for _, s, k, o in rows:
        if k == source.TYPE:
            if source.TERMS.get(o) == "Product":
                products.add(s)
            elif source.TERMS.get(o) == "Offer":
                offers.add(s)
        elif k in PREDICATES:
            nodes[s][PREDICATES[k]].add(o)
    location = address(value(graph))
    stats = Counter(pages=1, links=0)
    records = set()
    siblings = defaultdict(list)
    for p in products:
        number = value(single(nodes[p]["productID"]))
        if not re.fullmatch(rb"[1-9][0-9]*", number or b""):
            number = None
        for o in offers.intersection(nodes[p]["offers"]):
            stats["links"] += 1
            fields = nodes[o]
            fields_and_price = declarations(fields)
            if not location or not fields_and_price:
                continue
            price, code, active = fields_and_price
            stats["priced"] += 1
            product = set(map(value, nodes[p]["sku"]))
            offer = set(map(value, fields["sku"]))
            if product and offer and product != offer:
                stats["disagree"] += 1
            target = address(value(single(fields["url"])))
            if target and target[0] != location[0]:
                stats["external"] += 1
                target = None
            if target:
                stats["same_origin"] += 1
            if number:
                stats["decimal_id"] += 1
            if own := single(offer):
                siblings[p, code].append(
                    Record(
                        location[0], location, target, own, number, code, price, active
                    )
                )
            if sku := single(product | offer):
                stats["accepted"] += 1
                records.add(
                    Record(
                        location[0], location, target, sku, number, code, price, active
                    )
                )
    return stats, records, siblings


def identities(r):
    return {
        "sku": r.sku,
        "origin_sku": (r.origin, r.sku),
        "page_path": r.page[:2],
        "page": r.page,
        "page_sku": (r.page, r.sku),
        "link_path": r.link[:2] if r.link else None,
        "link": r.link,
        "link_sku": (r.link, r.sku),
        "number": r.number,
        "origin_number": (r.origin, r.number),
        "page_number": (r.page, r.number),
        "page_number_sku": (r.page, r.number, r.sku),
        "link_number": (r.link, r.number),
        "link_number_sku": (r.link, r.number, r.sku),
    }


def report(groups):
    values = Counter(
        keys=0,
        multiple=0,
        ambiguous=0,
        multi_sku=0,
        multi_id=0,
        multi_origin=0,
        rows=0,
        active=0,
        mixed_rows=0,
        wrong_stock=0,
        other_sku10=0,
        lower5=0,
        lower10=0,
        lower20=0,
    )
    affected = set()
    for rows in groups:
        values["keys"] += 1
        n = len(rows)
        values["rows"] += n
        values["active"] += sum(r.active for r in rows)
        if n < 2:
            continue
        values["multiple"] += 1
        values["multi_sku"] += len({r.sku for r in rows}) > 1
        values["multi_id"] += len({r.number for r in rows if r.number}) > 1
        values["multi_origin"] += len({r.origin for r in rows}) > 1
        if len({(r.price, r.active) for r in rows}) < 2:
            continue
        values["ambiguous"] += 1
        values["mixed_rows"] += n
        active = {}
        for row in rows:
            if row.active:
                active[row.sku] = min(active.get(row.sku, row.price), row.price)
        if not active:
            continue
        top = sorted((p, s) for s, p in active.items())[:2]
        for row in rows:
            if not row.active:
                values["wrong_stock"] += 1
                continue
            for cut in CUTS:
                values[f"lower{cut}"] += top[0][0] * 100 <= row.price * (100 - cut)
            if top[0][0] * 100 <= row.price * 90:
                affected.add(row.origin)
                values["other_sku10"] += any(
                    s != row.sku and p * 100 <= row.price * 90 for p, s in top
                )
    values["origins10"] = len(affected)
    return values


def compare(records, rules):
    table = {}
    for name in rules:
        groups = defaultdict(list)
        for row in records:
            groups[row.currency, identities(row)[name]].append(row)
        table[name] = report(groups.values())
    return table


def assess(records):
    linked = [r for r in records if r.link]
    numbered = [r for r in records if r.number]
    both = [r for r in linked if r.number]
    return {
        name: {
            "origins": len({r.origin for r in subset}),
            "keys": compare(subset, SETS[name]),
        }
        for name, subset in zip(SETS, (records, linked, numbered, both), strict=True)
    }


def sibling_rows(raw):
    by_sku = defaultdict(set)
    for r in raw:
        by_sku[r.sku].add((r.price, r.active))
    if len(by_sku) < 2 or not all(len(x) == 1 for x in by_sku.values()):
        return []
    return list({r.sku: r for r in raw}.values())


def concentration(siblings):
    # Exploratory check: rank by the number of affected observations,
    # not by the number of all qualifying page observations.
    affected = Counter()
    groups = 0
    for rows in siblings:
        n = report([rows])["other_sku10"]
        if n:
            affected[rows[0].origin] += n
            groups += 1
    if not affected:
        return {"groups": 0, "largest": 0, "remaining": report(siblings)}
    most = min(affected, key=lambda origin: (-affected[origin], origin))
    return {
        "groups": groups,
        "largest": affected[most],
        "remaining": report([rows for rows in siblings if rows[0].origin != most]),
    }


def gather(folder):
    require(digest(source.REPORT) == ARCHIVE)
    archive = json.loads(source.REPORT.read_text())
    stats = Counter()
    counts = Counter()
    records = []
    siblings = []
    for shard in archive["shards"]:
        path = folder / f"part_{shard['part']}.gz"
        require(digest(path) == shard["sha256"])
        previous = None
        for i, (g, rows) in enumerate(
            groupby(source.quads(path.read_bytes()), key=lambda r: r[0])
        ):
            if previous is not None:
                metrics, entries, related = previous
                stats.update(metrics)
                records.extend(entries)
                counts.update(r.origin for r in entries)
                for group in related.values():
                    if matched := sibling_rows(group):
                        siblings.append(matched)
            if i:
                previous = page(g, rows)
    for key in ("pages", "links"):
        require(stats[key] == archive["counts"][key])
    stats["unique"] = len(records)
    stats["origins"] = len(counts)
    largest = min(counts, key=lambda origin: (-counts[origin], origin))
    stats["largest"] = counts[largest]
    return {
        "sources": sources(),
        "sample": stats,
        "all": assess(records),
        "without_largest": assess([r for r in records if r.origin != largest]),
        "siblings": report(siblings),
        "concentration": concentration(siblings),
        "siblings_without_largest": report(
            [rows for rows in siblings if rows[0].origin != largest]
        ),
    }


def sources():
    return {p.name: digest(p) for p in (PLAN, source.REPORT, Path(source.__file__))}


def validate_counts(c):
    require(c.keys() == report([]).keys())
    require(all(type(v) is int and v >= 0 for v in c.values()))
    require(c["lower20"] <= c["lower10"] <= c["lower5"] <= c["active"] <= c["rows"])
    require(c["other_sku10"] <= c["lower10"] and c["origins10"] <= c["lower10"])
    require(c["wrong_stock"] <= c["rows"] - c["active"])
    require(c["ambiguous"] <= c["multiple"] <= c["keys"] <= c["rows"])
    require(2 * c["ambiguous"] <= c["mixed_rows"] <= c["rows"])
    require(c["lower5"] + c["wrong_stock"] <= c["mixed_rows"])
    require(
        all(
            c[field] <= c["multiple"]
            for field in ("multi_sku", "multi_id", "multi_origin")
        )
    )


def check(data):
    require(data["sources"] == sources())
    impact = data["concentration"]
    validate_counts(impact["remaining"])
    require(impact["groups"] <= data["siblings"]["ambiguous"])
    require(
        impact["remaining"]["other_sku10"] + impact["largest"]
        == data["siblings"]["other_sku10"]
    )
    sample = data["sample"]
    require(all(type(v) is int and v >= 0 for v in sample.values()))
    require(
        sample["unique"] <= sample["accepted"] <= sample["priced"] <= sample["links"]
    )
    require(sample["accepted"] + sample["disagree"] <= sample["priced"])
    require(sample["same_origin"] + sample["external"] <= sample["priced"])
    for scope in ("all", "without_largest"):
        reduced = scope == "without_largest"
        require(tuple(data[scope]) == tuple(SETS))
        base = data[scope]["page"]
        require(base["origins"] == sample["origins"] - reduced)
        require(
            base["keys"]["sku"]["rows"]
            == sample["unique"] - reduced * sample["largest"]
        )
        for subset, table in data[scope].items():
            keys = table["keys"]
            require(tuple(keys) == SETS[subset])
            require(len({(c["rows"], c["active"]) for c in keys.values()}) == 1)
            for c in keys.values():
                validate_counts(c)
                require(c["origins10"] <= table["origins"] <= c["rows"])
            for broad, tight in (
                ("sku", "origin_sku"),
                ("origin_sku", "page_sku"),
                ("page_path", "page"),
                ("page", "page_sku"),
                ("link_path", "link"),
                ("link", "link_sku"),
                ("number", "origin_number"),
                ("link_sku", "link_number_sku"),
            ):
                if tight in keys:
                    for field in (
                        "lower5",
                        "lower10",
                        "lower20",
                        "wrong_stock",
                        "mixed_rows",
                    ):
                        require(keys[tight][field] <= keys[broad][field])
        related = data["siblings_without_largest" if reduced else "siblings"]
        validate_counts(related)
        require(related["keys"] == related["multi_sku"])
        require(related["lower10"] == related["other_sku10"])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    data = load()
    if args.archive:
        require(gather(args.archive) == data)
    print(data["sample"])
    for name, table in data["all"].items():
        print(name, "origins", table["origins"])
        for field, counts in table["keys"].items():
            print(
                field,
                *(
                    counts[k]
                    for k in (
                        "rows",
                        "active",
                        "ambiguous",
                        "lower10",
                        "other_sku10",
                        "wrong_stock",
                    )
                ),
            )


if __name__ == "__main__":
    main()

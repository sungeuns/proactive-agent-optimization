"""Audit historical validity and availability hints without exporting product data."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from itertools import groupby
from urllib.parse import urlsplit

from optional import market_dates
from optional import market_sample as sample

REPORT = sample.ROOT / "results" / "market-starts.json"
TERMS = {
    **sample.TERMS,
    **{
        f"<{protocol}://schema.org/{name}>".encode(): name
        for protocol in ("http", "https")
        for name in ("validFrom", "availabilityStarts")
    },
}
# October 3–16 crawl. Include an extra day per edge for unknown local time zones.
FIRST = date(2024, 10, 2)
LAST = date(2024, 10, 17)
VARIABLES = ("validFrom", "availabilityStarts", "validThrough", "priceValidUntil")
COMMON = ("links", "basic", "expiry", "offset", "basic_expiry", "basic_offset")
METRICS = (
    *COMMON,
    "valid_from",
    "offer_start",
    "spec_start",
    "start_no_parse",
    "start_date",
    "start_local",
    "start_offset",
    "start_with_expiry",
    "start_and_end_offset",
    "start_on_priced_node",
    "start_on_priced_node_offset",
    "availability_starts",
    "availability_starts_offset",
    "basic_start",
    "basic_start_offset",
    "basic_expiry_without_start",
    "basic_start_with_expiry",
    "basic_start_on_priced_node",
    "basic_availability_starts",
    "basic_start_date_before_crawl",
    "basic_start_date_near_crawl",
    "basic_start_date_after_crawl",
)


def links(rows):
    """Resolve only direct typed links and immediate price specifications in one graph."""
    products, offers = set(), set()
    nodes = defaultdict(lambda: defaultdict(set))
    for _, subject, predicate, obj in rows:
        if predicate == sample.TYPE:
            kind = TERMS.get(obj)
            if kind == "Product":
                products.add(subject)
            elif kind == "Offer":
                offers.add(subject)
        elif key := TERMS.get(predicate):
            nodes[subject][key].add(obj)
    for product in products:
        for offer in offers.intersection(nodes[product]["offers"]):
            core = sample.fields(nodes, product, offer)
            specs = set(nodes[offer]["priceSpecification"]) - {offer}
            priced = {
                n
                for n in {offer, *specs}
                if nodes[n]["price"] and nodes[n]["priceCurrency"]
            }
            direct = nodes[offer]["validFrom"]
            indirect = {v for s in specs for v in nodes[s]["validFrom"]}
            starts = direct | indirect
            on_price = {v for s in priced for v in nodes[s]["validFrom"]}
            available = nodes[offer]["availabilityStarts"]
            kind = max(map(sample.precision, starts), default=0)
            basic = core["basic"]
            flags = {k for k in COMMON if core[k]}
            if available:
                flags.add("availability_starts")
                if any(sample.precision(t) == 3 for t in available):
                    flags.add("availability_starts_offset")
            if direct:
                flags.add("offer_start")
            if indirect:
                flags.add("spec_start")
            if on_price:
                flags.add("start_on_priced_node")
                if any(sample.precision(t) == 3 for t in on_price):
                    flags.add("start_on_priced_node_offset")
            if starts:
                flags.add("valid_from")
                flags.add(
                    ("start_no_parse", "start_date", "start_local", "start_offset")[
                        kind
                    ]
                )
                if core["expiry"]:
                    flags.add("start_with_expiry")
                if kind == 3 and core["offset"]:
                    flags.add("start_and_end_offset")
            elif basic and core["expiry"]:
                flags.add("basic_expiry_without_start")
            if basic:
                if starts:
                    flags.add("basic_start")
                for key in (
                    "start_offset",
                    "start_with_expiry",
                    "start_on_priced_node",
                    "availability_starts",
                ):
                    if key in flags:
                        flags.add("basic_" + key)
            # Count the joint date window only when both are unique on the Offer.
            window = (one_day(direct), one_day(nodes[offer]["validThrough"]))
            if basic and window[0]:
                period = {
                    "earlier": "before",
                    "later": "after",
                    "overlap_or_boundary": "near",
                }
                flags.add(
                    "basic_start_date_" + period[compare_day(window[0])] + "_crawl"
                )
            skus = nodes[product]["sku"] | nodes[offer]["sku"]
            yield flags, skus, window


def one_day(terms):
    if len(terms) != 1:
        return None
    value = next(iter(terms))
    if sample.precision(value) == 1:
        return date.fromisoformat(value.split(b'"')[1].decode())
    return None


def compare_day(day):
    if day < FIRST:
        return "earlier"
    if day > LAST:
        return "later"
    return "overlap_or_boundary"


def report(pages):
    hosts = defaultdict(Counter)
    quads, paths, timings, all_flags = Counter(), Counter(), Counter(), Counter()
    distinct_dates, windows = Counter(), Counter()
    by_sku, coverage = defaultdict(set), Counter()
    page_count = 0
    for host, rows in pages:
        page_count += 1
        for _, _, predicate, _ in rows:
            name = TERMS.get(predicate)
            if name in VARIABLES:
                quads[name] += 1
        present = set()
        for flags, skus, (first, last) in links(rows):
            hosts[host].update(flags)
            present.update(flags)
            all_flags.update(flags)
            if not skus:
                coverage["absent"] += 1
            elif len(skus) != 1:
                coverage["multiple"] += 1
            else:
                sku = next(iter(skus))
                if sku.startswith(b'"') and sku.split(b'"')[1].strip():
                    by_sku[host, sku].update(flags)
                    coverage["single_literal"] += 1
                else:
                    coverage["empty_or_nonliteral"] += 1
            if first:
                distinct_dates[first] += 1
                timings["start_" + compare_day(first)] += 1
                if last:
                    windows[first, last] += 1
                    timings["end_" + compare_day(last)] += 1
                    span = (last - first).days
                    if span < 0:
                        timings["end_before_start"] += 1
                    elif span > 30:
                        timings["gap_over_30_days"] += 1
                    else:
                        timings["gap_0_to_30_days"] += 1
        paths.update(present)
    counts = {k: all_flags[k] for k in METRICS}
    if not set(all_flags) <= set(counts):
        raise ValueError("Unexpected metric")
    distinct = Counter(k for keys in by_sku.values() for k in keys)
    return {
        "pages": page_count,
        "raw_terms": {k: quads[k] for k in VARIABLES},
        "links": counts,
        "pages_with_any": {k: paths[k] for k in METRICS},
        "hosts_with_any": {k: sum(v[k] > 0 for v in hosts.values()) for k in METRICS},
        "largest_contributor_per_metric": {
            k: max((v[k] for v in hosts.values()), default=0) for k in METRICS
        },
        "distinct_host_sku_with_any": {k: distinct[k] for k in METRICS},
        "direct_dates": {
            **{
                k: timings[k]
                for k in (
                    "start_earlier",
                    "start_later",
                    "start_overlap_or_boundary",
                    "end_earlier",
                    "end_later",
                    "end_overlap_or_boundary",
                    "end_before_start",
                    "gap_0_to_30_days",
                    "gap_over_30_days",
                )
            },
            "distinct_starts": len(distinct_dates),
            "most_common_start_links": max(distinct_dates.values(), default=0),
            "pair_links": sum(windows.values()),
            "distinct_pairs": len(windows),
            "most_common_pair_links": max(windows.values(), default=0),
        },
        "sku_coverage": {
            key: coverage[key]
            for key in ("absent", "multiple", "single_literal", "empty_or_nonliteral")
        },
    }


def exploratory():
    """Recheck an existing, nonrandom prefix separately. Never pool these counts."""

    prefix = (sample.SOURCES / "part_0.gz").read_bytes()
    if len(prefix) != 2 * sample.SIZE:
        raise ValueError("Unexpected exploratory prefix size")

    def interior():
        seen, previous = set(), None
        for i, (graph, rows) in enumerate(
            groupby(sample.quads(prefix), lambda q: q[0])
        ):
            if graph in seen:
                raise ValueError("Repeated page in exploratory prefix")
            seen.add(graph)
            if previous:
                yield previous
            if i:
                host = urlsplit(graph[1:-1].decode()).hostname
                if not host:
                    raise ValueError("Missing page hostname")
                previous = host, list(rows)

    stats = report(interior())
    return {
        "part": 0,
        "prefix_bytes": len(prefix),
        "sha256": hashlib.sha256(prefix).hexdigest(),
        "pages": stats["pages"],
        "hosts": stats["hosts_with_any"]["links"],
        "counts": {
            k: stats["links"][k]
            for k in (
                "links",
                "basic",
                "expiry",
                "basic_expiry",
                "valid_from",
                "availability_starts",
                "start_offset",
            )
        },
    }


def generate():
    archive = json.loads(sample.REPORT.read_bytes())
    if [s["part"] for s in archive["shards"]] != list(sample.PARTS):
        raise ValueError("Unexpected partition sample")
    audit = report(market_dates.pages())
    expected = archive["counts"]
    if audit["pages"] != expected["pages"] or any(
        audit["links"][k] != expected[k] for k in COMMON
    ):
        raise ValueError("Historical paths disagree with initial audit")
    return {"release": archive["release"], **audit}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="verify the 16 primary prefixes"
    )
    mode.add_argument(
        "--extra-check", action="store_true", help="also verify the exploratory prefix"
    )
    args = parser.parse_args()
    data = generate()
    if args.check or args.extra_check:
        expected = json.loads(REPORT.read_bytes())
        if args.extra_check:
            data["exploratory"] = exploratory()
        else:
            expected.pop("exploratory")
        if expected != data:
            raise SystemExit("Historical start coverage changed")
    else:
        data["exploratory"] = exploratory()
        REPORT.write_text(
            json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf8"
        )
    print(data["links"], data["direct_dates"])

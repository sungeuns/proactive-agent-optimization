"""Deadline-only counterfactual on the exact historical WDC product sample."""

import argparse
import hashlib
import json
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from itertools import groupby
from math import fsum
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from optional import market_sample as sample
from tools.prepare_catalog import Invalid, exclusive_end, prepare

REPORT = sample.ROOT / "results" / "market-dates.json"
ZONE = "America/New_York"
DAY = timedelta(days=1)
UNITS = ("links", "basic", "basic_date", "basic_offset")


def pages():
    """Reuse verified prefixes and the same interior page boundary rule."""
    archive = json.loads(sample.REPORT.read_bytes())
    for shard in archive["shards"]:
        prefix = (sample.SOURCES / f"part_{shard['part']}.gz").read_bytes()
        if hashlib.sha256(prefix).hexdigest() != shard["sha256"]:
            raise ValueError("Unexpected historical input")
        prev = None
        for i, (graph, rows) in enumerate(
            groupby(sample.quads(prefix), lambda row: row[0])
        ):
            if prev is not None:
                yield prev
            if i:
                hostname = urlsplit(graph[1:-1].decode()).hostname
                prev = hashlib.sha256(hostname.encode()).digest(), list(rows)


def links(rows):
    products, offers = set(), set()
    nodes = defaultdict(lambda: defaultdict(set))
    for _, subject, predicate, obj in rows:
        if predicate == sample.TYPE:
            kind = sample.TERMS.get(obj)
            if kind == "Product":
                products.add(subject)
            if kind == "Offer":
                offers.add(subject)
        elif key := sample.TERMS.get(predicate):
            nodes[subject][key].add(obj)
    for product in products:
        for offer in offers.intersection(nodes[product]["offers"]):
            flags = sample.fields(nodes, product, offer)
            prices = [offer, *nodes[offer]["priceSpecification"]]
            codes = {
                c
                for p in prices
                if nodes[p]["price"]
                for c in nodes[p]["priceCurrency"]
            }
            terms = [
                (p, k, v)
                for p in prices
                for k in ("priceValidUntil", "validThrough")
                for v in nodes[p][k]
            ]
            mode, text = "other", ""
            if flags["basic"] and len(terms) == 1 and terms[0][0] == offer:
                _, key, value = terms[0]
                kind = sample.precision(value)
                if (kind == 1 and key == "priceValidUntil") or kind == 3:
                    text = value.split(b'"')[1].decode()
                    mode = "date" if kind == 1 else key
            yield tuple(int(flags[u]) for u in UNITS), codes == {b'"USD"'}, mode, text


def convert(day):
    """Test a declared inclusive last day. Never infer it from currency."""
    try:
        return exclusive_end(day, ZONE)
    except Invalid:
        return None


def check_timestamps(values):
    """Use the actual public reader on unique time literals only."""
    script = """
    const {instant} = require('./docs/offer.js');
    const values = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
    console.log(JSON.stringify(values.map(t => {
        try { return instant(t); }
        catch (error) { if (error.code === 'time') return null; throw error; }
    })));
    """
    ordered = sorted(values)
    result = subprocess.run(
        ["node", "-e", script],
        cwd=sample.ROOT,
        input=json.dumps(ordered),
        text=True,
        capture_output=True,
        check=True,
    )
    return dict(zip(ordered, json.loads(result.stdout), strict=True))


def validate_projection(converted, *, timestamp=False):
    """Only the deadline is historical. The remaining fields are controlled inputs."""

    def check(days):
        blocks = [
            {
                "@context": "https://schema.org",
                "@type": "Product",
                "sku": f"fixture-{i}",
                "offers": {
                    "@type": "Offer",
                    "priceCurrency": "USD",
                    "price": "1.00",
                    "availability": "https://schema.org/InStock",
                    "priceValidUntil": day,
                },
            }
            for i, day in enumerate(days)
        ]
        try:
            data = prepare(
                json.dumps(blocks).encode(),
                version=1,
                observed_at="2024-10-01T00:00:00Z",
                scope="USD-US-all-in",
                through_zone=None if timestamp else ZONE,
                price_instant=timestamp,
                fixed_shipping="0",
            )
        except Invalid:
            # Distinguish individual rejections from failed batches.
            if len(days) == 1:
                return set()
            mid = len(days) // 2
            return check(days[:mid]) | check(days[mid:])
        compiled = json.loads(data)["blocks"]
        for day, item in zip(days, compiled, strict=True):
            offer = item["offers"]
            if "priceValidUntil" in offer or offer["validThrough"] != converted[day]:
                raise ValueError("Compiled date disagrees with policy")
        return set(days)

    days = sorted(day for day in converted if converted[day])
    accepted = set()
    for i in range(0, len(days), 32):
        accepted.update(check(days[i : i + 32]))
    return accepted


def calendar(day, end):
    local = datetime.fromisoformat(end)
    utc = local.astimezone(timezone.utc)
    naive = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    shift = (utc - naive - DAY).total_seconds() / 3600
    start = naive.replace(tzinfo=ZoneInfo(ZONE)).astimezone(timezone.utc)
    duration = (utc - start).total_seconds() / 3600
    return f"shift_hours_{shift:g}", f"day_hours_{duration:g}"


def summarize(records, converted, epochs, accepted):
    counts = Counter(
        dict.fromkeys(
            (
                *UNITS,
                "direct_date",
                "converted",
                "compiler_rejected",
                "reader_rejected",
                "zoned_validThrough",
                "zoned_priceValidUntil",
                "shift_hours_4",
                "shift_hours_5",
                "day_hours_23",
                "day_hours_24",
                "day_hours_25",
                "before_crawl_month",
                "year_2035_or_later",
                "projection_passed",
                "projection_rejected",
                "zoned_format_rejected",
                "timestamp_projection_passed",
                "timestamp_projection_rejected",
            ),
            0,
        )
    )
    hosts = defaultdict(Counter)
    dates = Counter()
    for (host, flags, _, mode, text), n in records.items():
        for k, present in zip(UNITS, flags):
            if present:
                counts[k] += n
                hosts[k][host] += n
        if mode == "other":
            continue
        if mode == "date":
            dates[text] += n
            counts["direct_date"] += n
            hosts["direct_date"][host] += n
            counts["before_crawl_month"] += n * (text < "2024-10-01")
            counts["year_2035_or_later"] += n * (text >= "2035-01-01")
            end = converted[text]
            if not end:
                counts["compiler_rejected"] += n
                continue
            if epochs[end] is None:
                counts["reader_rejected"] += n
                continue
            counts[
                "projection_passed" if text in accepted else "projection_rejected"
            ] += n
            if epochs[end] != datetime.fromisoformat(end).timestamp():
                raise ValueError("Python and Node disagree on the deadline instant")
            for k in calendar(text, end):
                counts[k] += n
            key = "converted"
        elif epochs[text] is not None:
            key = "zoned_" + mode
            if mode == "priceValidUntil":
                counts[
                    (
                        "timestamp_projection_passed"
                        if text in accepted
                        else "timestamp_projection_rejected"
                    )
                ] += n
        else:
            counts["zoned_format_rejected"] += n
            continue
        counts[key] += n
        hosts[key][host] += n
    counts["zoned_direct"] = (
        counts["zoned_validThrough"] + counts["zoned_priceValidUntil"]
    )
    counts["conditional_ceiling"] = counts["zoned_direct"] + counts["converted"]
    hosts["zoned_direct"] = hosts["zoned_validThrough"] + hosts["zoned_priceValidUntil"]
    hosts["conditional_ceiling"] = hosts["zoned_direct"] + hosts["converted"]
    basic = hosts["basic"]
    return {
        "counts": counts,
        "unique_dates": len(dates),
        "most_common_date_links": max(dates.values(), default=0),
        "unique_dates_projected": len(accepted.intersection(dates)),
        "unique_dates_converted": sum(
            bool(converted[d]) and epochs[converted[d]] is not None for d in dates
        ),
        "mean_host_percent_of_basic": {
            key: round(
                fsum(hosts[key][h] / n for h, n in basic.items()) * 100 / len(basic), 6
            )
            for key in ("zoned_direct", "converted", "conditional_ceiling")
        },
        "hosts_with_any": {
            k: len(hosts[k])
            for k in (
                *UNITS,
                "direct_date",
                "converted",
                "zoned_validThrough",
                "zoned_priceValidUntil",
                "zoned_direct",
                "conditional_ceiling",
            )
        },
    }


def generate():
    records, by_host = Counter(), Counter()
    for host, rows in pages():
        for flags, usd, mode, text in links(rows):
            records[host, flags, usd, mode, text] += 1
            by_host[host] += 1
    largest = max(by_host, key=by_host.get)
    converted = {
        text: convert(text) for text in {r[-1] for r in records if r[-2] == "date"}
    }
    existing = {r[-1] for r in records if r[-2] in ("priceValidUntil", "validThrough")}
    epochs = check_timestamps(existing | {v for v in converted.values() if v})
    accepted = validate_projection(converted)
    direct = {
        r[-1]
        for r in records
        if r[-2] == "priceValidUntil" and epochs[r[-1]] is not None
    }
    accepted.update(validate_projection({t: t for t in direct}, timestamp=True))
    out = {"zone": ZONE}
    for name, usd, drop in (
        ("all", False, False),
        ("usd", True, False),
        ("without_largest", False, True),
        ("usd_without_largest", True, True),
    ):
        selected = {
            k: n
            for k, n in records.items()
            if (not usd or k[2]) and (not drop or k[0] != largest)
        }
        out[name] = summarize(selected, converted, epochs, accepted)
    source = json.loads(sample.REPORT.read_bytes())
    for scope, key in (("all", "counts"), ("without_largest", "without_largest")):
        for unit in UNITS:
            if out[scope]["counts"][unit] != source[key][unit]:
                raise ValueError("Source denominators changed")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = generate()
    raw = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    if args.check:
        if REPORT.read_bytes() != raw:
            raise SystemExit(
                "Market date analysis changed. See research/market-dates.md"
            )
    else:
        REPORT.write_bytes(raw)
    print(report["all"])

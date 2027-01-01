"""SP95 cross-fuel replay of the frozen public-topic delivery experiment."""

import argparse
import hashlib
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_topics as topics

field = topics.prior.ref.field
source, base = field.source, topics.prior.base
YEARS, MAIN, EXTRA = topics.YEARS, topics.prior.MAIN, topics.prior.EXTRA
totals = topics.totals
STEM = field.STEM + "-window-fuel"
PLAN = topics.prior.ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = topics.prior.ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "34e8e149ad86e67647636fc21168f9532a529c946ba29b0479990e58253b8157"
PIN = "1e4e3a3ef9e11485e146af268f5d1831a46bc2034d77ae23a252ed37aefb075d"
FUEL = "SP95"
CREDIT = topics.CREDIT | {
    "changes": "French SP95 (id 2), 2018–2025. Frozen topic-width comparison on anonymous eligibility and delivery counts. No actual subscriptions or notifications."
}
SUPPORT = (
    "stations",
    "automatic",
    "invalid",
    "missing",
    "sp95",
    "source_updates",
    "no_fresh_start",
    "interrupted",
    "selected",
)


def trace(station):
    """Mirror station_history.trace using only SP95 and its own outages."""
    quotes = {}
    for q in station.findall('./prix[@id="2"]'):
        if q.get("nom") != FUEL:
            raise ValueError("unexpected SP95 label")
        t = source.instant(q.attrib["maj"])
        value = source.amount(q.attrib["valeur"])
        if quotes.setdefault(t, value) != value:
            raise ValueError("ambiguous price")
    if not quotes:
        return None
    outages = Counter()
    for row in station.findall('./rupture[@id="2"]') + station.findall("fermeture"):
        if not row.attrib:
            continue
        start = source.instant(row.attrib["debut"])
        outages[start] += 1
        if row.get("fin"):
            end = source.instant(row.attrib["fin"])
            if end <= start:
                raise ValueError("invalid outage")
            outages[end] -= 1
    times, prices = [], []
    blocked = 0
    last = None
    for t in sorted(quotes.keys() | outages.keys()):
        blocked += outages[t]
        last = quotes.get(t, last)
        amount = last if last and not blocked else None
        if not prices or prices[-1] != amount:
            times.append(t)
            prices.append(amount)
    return sorted(quotes), times, prices


def select(station, year, support):
    support["stations"] += 1
    if station.find('./horaires[@automate-24-24="1"]') is None:
        return None
    support["automatic"] += 1
    try:
        path = trace(station)
    except ValueError:
        support["invalid"] += 1
        return None
    if path is None:
        support["missing"] += 1
        return None
    shift = field.base.ENROLL - source.instant(year + "-04-07T00:00:00")
    ticks, changes, values = path
    aligned = ([t + shift for t in ticks], [t + shift for t in changes], values)
    # Original selector calls its input counter "diesel". Keep that internal.
    result = field.base.select(aligned, support)
    if result is None:
        return None
    support["selected"] += 1
    ts, raw = result
    prices = (
        topics.prior.grid.band.rhythm.holdout.normalize(raw)
        if int(year) <= 2021
        else raw
    )
    require(len(prices) == len(ts) and prices[0] > 22 and min(prices) > 0)
    return ts, prices


def panel(year):
    path = source.ARCHIVE.with_name(year + ".zip")
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == YEARS[year])
    ids = set()
    series = []
    support = dict.fromkeys((*field.SUPPORT, "missing"), 0)
    with ZipFile(path) as z, z.open(f"PrixCarburants_annuel_{year}.xml") as raw:
        for _, station in ElementTree.iterparse(raw):
            if station.tag != "pdv":
                continue
            key = station.attrib["id"]
            require(key not in ids)
            ids.add(key)
            selected = select(station, year, support)
            if selected is not None:
                series.append(selected)
            station.clear()
    support["sp95"] = support.pop("diesel")
    require(len(series) == support["selected"])
    r = topics.empty()
    for i in range(0, len(series), 100):
        group = series[i : i + 100]
        anchors = [values[0] for _, values in group]
        for w in range(4, 24):
            topics.week(r, topics.prior.grid.band.events(group, w), anchors)
    return support, r


def validate(s, r):
    base.counts(s, SUPPORT)
    topics.prior.add(topics.empty(), r)
    require(s["automatic"] == s["invalid"] + s["missing"] + s["sp95"] <= s["stations"])
    require(
        s["sp95"]
        == s["no_fresh_start"] + s["interrupted"] + s["selected"]
        <= s["source_updates"]
    )
    n = s["selected"]
    require(r["item_weeks"] == 20 * n and r["weeks"] == 20 * ((n + 99) // 100))
    require(r["comparisons"] == 5 * r["items"] and r["segments"] <= r["edits"])
    require(r["publications"] <= r["items"] <= r["edits"])
    require(
        r["strict"] <= min(r["eligible"], r["target"])
        and r["eligible"] <= r["useful"] <= r["items"] - r["no_longer_active"]
    )
    require(
        r["active"] <= min(r["target"], r["item_weeks"])
        and r["target"] <= r["episodes"]
    )
    top = r["widths"]["100"]
    for key, d in r["widths"].items():
        width = int(key)
        require(
            r["items"]
            <= d["deliveries"]
            <= top["deliveries"]
            <= r["publications"] * 100
        )
        require(d["active_items"] == top["active_items"] <= r["items"])
        require(d["active_items"] <= d["active_deliveries"] <= d["deliveries"])
        require(d["filtered"] <= (len(topics.HOURLY) - 1) * r["item_weeks"])
        # Directly recalculate exposure from the quotient and remainder.
        expected = 0
        for i in range(0, n, 100):
            length = min(100, n - i)
            parts = max(1, length // width)
            small, large_count = divmod(length, parts)
            expected += (parts - large_count) * small**2 + large_count * (
                small + 1
            ) ** 2
        require(d["exposed"] == 20 * expected)
        require(d["undersized"] == (20 * (n % 100) if n % 100 < width else 0))
    require(r["widths"]["1"]["deliveries"] == r["items"])


def check(doc):
    require(set(doc) == {"plan", "reference", "credit", "fuel", "support", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["reference"] == topics.PIN
        and doc["credit"] == CREDIT
        and doc["fuel"] == FUEL
    )
    require(doc["support"].keys() == doc["panels"].keys() == YEARS.keys())
    topics.read()
    for year, r in doc["panels"].items():
        validate(doc["support"][year], r)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        results = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {
            "plan": PLAN_SHA,
            "reference": topics.PIN,
            "credit": CREDIT,
            "fuel": FUEL,
            "support": {y: s for y, (s, _) in results.items()},
            "panels": {y: r for y, (_, r) in results.items()},
        }
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--measure", action="store_true")
    g.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(base.canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(measure() == doc)
    for years in (MAIN, EXTRA, YEARS):
        r = totals(doc, years)
        print(len(years), r["strict"], r["target"], r["hourly"], r["widths"]["10"])

"""Replay public update clocks with and without outages and preserved observation times."""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from tools.sale_times import unique

from . import station_history as station
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-source-history.json"
PLAN = ROOT / "research/catch-source-history-plan.ko.md"
PLAN_SHA = "ba54359157be6882b3b40a8c63bc3d47aea02f349326aa2c789b0ed791441df9"
PIN = "8f630bfa9eb75772fe83a3678b8851fdd4e391951c973a8adf18571cebfb47a6"
YEARS = {
    "2022": "8e800c702d46a54f3e2d81534180ae24f70bd92b095cbf8c2be8bca22a4a0da8",
    "2025": "383379223bd43f9d28626e203b53fc01bb248e8f85dfe88e2bdd9830231345ad",
}
FUELS = {"3": "E85", "4": "GPLc"}
CAPS = ("minus_one", "opening")
HOURS = (1, 3, 12, 24)
ARMS = ("history", "current", "no_rupture", "heartbeat", "lag", "resaved")
LABELS = ("silent", "first", "later", "blocked", "price_mismatch", "unverified")
H = 3600
DAY = 24 * H
AGE = 3 * H


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "script": digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        "clock": digest(Path(station.__file__).read_bytes()),
        "archives": YEARS,
        "credit": {
            "source": "Ministère de l’Économie, Prix Carburants, France 2022 and 2025",
            "url": "https://www.prix-carburants.gouv.fr/rubrique/opendata/",
            "license": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
            "changes": "Aggregate paired simulations on E85 and GPLc update labels and interruption records. No measured publication or delivery times.",
        },
        "age_seconds": AGE,
        "hypothetical_lag_seconds": H,
        "columns": ["first_within_day", "recorded_age_band", *ARMS, "registrations"],
    }


def trace(node, fid):
    quotes = {}
    for p in node.findall(f'./prix[@id="{fid}"]'):
        need(p.get("nom") == FUELS[fid])
        t = station.instant(p.attrib["maj"])
        price = station.amount(p.attrib["valeur"])
        need(quotes.setdefault(t, price) == price)
    if not quotes:
        return None
    blocks = Counter()
    closures = Counter()
    breaks = closed = 0
    for p in node.findall(f'./rupture[@id="{fid}"]') + node.findall("fermeture"):
        if not p.attrib:
            continue
        start = station.instant(p.attrib["debut"])
        if p.tag == "fermeture":
            closed += 1
            dst = closures
        else:
            breaks += 1
            dst = blocks
        dst[start] += 1
        if p.get("fin"):
            end = station.instant(p.get("fin"))
            need(end > start)
            dst[end] -= 1
    blocked = shut = 0
    events = []
    for t in sorted(quotes.keys() | blocks.keys() | closures.keys()):
        blocked += blocks[t]
        shut += closures[t]
        events.append((t, quotes.get(t), bool(blocked or shut), bool(shut)))
    return events, breaks, closed


def project(events, cap, omit=False):
    """At every event, record the original high witness and its synthetic hourly copy."""
    sequence = []
    price = above = anchor = copy = None
    first = None
    episode = None
    for t, quote, blocked, shut in events:
        off = shut if omit else blocked
        if off or quote == 0:
            price = above = anchor = copy = episode = None
        elif quote is not None:
            price = quote
            if price > cap:
                above = t
                anchor = copy = episode = None
            elif above is not None:
                anchor = above
                # Only repeat a high that was still available just before
                # the next low. Repeating lows cannot create a new crossing.
                copy = max(above, (t - 1) // H * H)
                above = None
                episode = t
                if first is None and t - anchor <= AGE:
                    first = t
        sequence.append((price, off, anchor, copy, episode))
    return sequence, first


def fresh(price, anchor, t):
    return price if anchor is not None and t - anchor <= AGE else None


def judge(prediction, truth):
    label, price = truth
    if prediction is None:
        return "silent"
    if label == "blocked":
        return "blocked"
    if not price:
        return "unverified"
    if price != prediction:
        return "price_mismatch"
    return label


def oracle(events, cap):
    """Independent adjacent-pair enumeration and a forward scan to each exclusive end."""
    intervals = []
    for i, (when, price, off, _) in enumerate(events):
        if i == 0 or off or not price or price > cap:
            continue
        k = i - 1
        while k >= 0 and events[k][1] is None and not events[k][2]:
            k -= 1
        if k < 0:
            continue
        high, previous, was_off, _ = events[k]
        if was_off or not previous or previous <= cap or when - high > AGE:
            continue
        end = high + AGE + 1
        for at, quote, blocked, _ in events[i + 1 :]:
            if blocked or quote == 0 or (quote and quote > cap):
                end = min(end, at)
                break
        intervals.append((when, end))
    return intervals


def classify(events, cap, panels):
    seq, first = project(events, cap)
    other = project(events, cap, True)[0] if any(e[2] for e in events) else seq
    gold = oracle(events, cap)
    need(first == (gold[0][0] if gold else None))
    times = [e[0] for e in events]
    quotes = [t for t, p, *_ in events if p is not None]
    for hr, bins in panels.items():
        t = hr * H
        i = bisect_right(times, t) - 1
        j = bisect_right(times, t - H) - 1
        price, off, anchor, copy, episode = seq[i]
        live = fresh(price, anchor, t)
        label = (
            "blocked"
            if off
            else "unverified"
            if not live
            else "first"
            if first == episode
            else "later"
        )
        expected = next((k for k, (a, b) in enumerate(gold) if a <= t < b), None)
        need(
            bool(live) == (expected is not None)
            and (label == "first") == (expected == 0)
        )
        truth = label, price
        age = t - quotes[bisect_right(quotes, t) - 1]
        age_band = "le1" if age <= H else "le3" if age <= AGE else "over3"
        current = price if t <= AGE and price and events[0][1] > cap >= price else None
        old = seq[j]
        predictions = (
            live,
            current,
            fresh(other[i][0], other[i][2], t),
            fresh(price, copy, t),
            fresh(old[0], old[2], t),
            fresh(old[0], old[2], t - H),
        )
        bins[
            (int(first is not None), age_band, *(judge(p, truth) for p in predictions))
        ] += 1


def empty():
    return {p: {h: Counter() for h in HOURS} for p in CAPS}


def exclusions(year):
    skip = set()
    for month in (3, 10):
        end = date(int(year), month, 31)
        sunday = end - timedelta(days=(end.weekday() + 1) % 7)
        x = (sunday - station.ORIGIN).days
        skip.update((x, x - 1))
    return (
        skip,
        station.instant(year + "-01-01T00:00:00"),
        station.instant(str(int(year) + 1) + "-01-01T00:00:00"),
    )


def collect(trace_data, s, panels, limits):
    events, breaks, closed = trace_data
    skip, start, stop = limits
    s["stations"] += 1
    s["interruptions"] += breaks
    s["closures"] += closed
    previous = None
    times = [e[0] for e in events]
    for i, (t, price, blocked, _) in enumerate(events):
        if price is None:
            continue
        s["observations"] += 1
        if previous is not None:
            gap = t - previous
            s["adjacent"] += 1
            s["within_1h"] += gap <= H
            s["within_3h"] += gap <= AGE
            s["within_24h"] += gap <= DAY
        previous = t
        if t < start or t + DAY >= stop or t // DAY in skip:
            s["boundary"] += 1
        elif blocked or price <= 1:
            s["not_open"] += 1
        else:
            s["registrations"] += 1
            end = bisect_right(times, t + DAY)
            window = [(a - t, p, b, c) for a, p, b, c in events[i:end]]
            for p in CAPS:
                classify(window, price - int(p == "minus_one"), panels[p])


def raw(year):
    limits = exclusions(year)
    data = {f: empty() for f in FUELS.values()}
    support = {f: Counter() for f in FUELS.values()}
    path = station.ARCHIVE.with_name(year + ".zip")
    need(digest(path.read_bytes()) == YEARS[year])
    ids = set()
    with (
        ZipFile(path) as archive,
        archive.open(f"PrixCarburants_annuel_{year}.xml") as stream,
    ):
        for _, node in ET.iterparse(stream):
            if node.tag != "pdv":
                continue
            key = node.attrib["id"]
            need(key not in ids)
            ids.add(key)
            if node.find('./horaires[@automate-24-24="1"]') is not None:
                for fid, f in FUELS.items():
                    s = support[f]
                    s["automatic"] += 1
                    try:
                        item = trace(node, fid)
                    except ValueError:
                        s["invalid"] += 1
                        continue
                    if item is None:
                        s["no_prices"] += 1
                    else:
                        collect(item, s, data[f], limits)
            node.clear()
    return support, data


def tally(cells, n):
    ages = Counter()
    outcomes = {m: dict.fromkeys(LABELS, 0) for m in ARMS}
    eligible = 0
    for (first, age, *labels), count in cells.items():
        need(type(count) is int and count > 0 and first in (0, 1))
        need(age in ("le1", "le3", "over3") and len(labels) == len(ARMS))
        ages[age] += count
        eligible += first * count
        need(labels[0] in ("silent", "first", "later"))
        need(first or labels[0] == "silent")
        need(labels[0] == "silent" or labels[3] == labels[0])
        for arm, label in zip(ARMS, labels, strict=True):
            need(label in LABELS)
            if label in ("first", "later"):
                need(label == labels[0])
            outcomes[arm][label] += count
    need(sum(ages.values()) == n)
    live = outcomes["history"]["first"]
    for row in outcomes.values():
        row["issued"] = n - row["silent"]
        row["missed_live"] = live - row["first"]
        row["wrong"] = row["blocked"] + row["price_mismatch"] + row["unverified"]
        need(row["issued"] == row["first"] + row["later"] + row["wrong"])
        need(0 <= row["first"] <= live <= eligible)
    return eligible, {"live_first": live, "age": ages, "arms": outcomes}


def summarize(data, n):
    record = {"registrations": n, "caps": {}}
    for cap, series in data.items():
        counts = {}
        eligible = None
        for h, cells in series.items():
            count, counts[str(h)] = tally(cells, n)
            need(eligible is None or count == eligible)
            eligible = count
        record["caps"][cap] = {"eligible": eligible, "returns": counts}
    return record


def pack(data):
    return {
        k: {
            str(h): [[*key, n] for key, n in sorted(v.items())]
            for h, v in series.items()
        }
        for k, series in data.items()
    }


def unpack(raw_data):
    data = empty()
    for k, series in data.items():
        for h, v in series.items():
            v.update({tuple(row[:-1]): row[-1] for row in raw_data[k][str(h)]})
    exact(pack(data), raw_data)
    return data


def combine(groups):
    all_cells = empty()
    total = Counter()
    reports = {}
    for label, group in groups.items():
        support = Counter(group["support"])
        need(
            support["automatic"]
            == support["stations"] + support["no_prices"] + support["invalid"]
        )
        need(
            support["observations"]
            == support["registrations"] + support["not_open"] + support["boundary"]
        )
        need(support["observations"] == support["stations"] + support["adjacent"])
        need(
            0
            <= support["within_1h"]
            <= support["within_3h"]
            <= support["within_24h"]
            <= support["adjacent"]
        )
        total.update(support)
        cells = unpack(group["counts"])
        reports[label] = summarize(cells, support["registrations"])
        for k, panel in all_cells.items():
            for h, b in panel.items():
                b.update(cells[k][h])
    return {
        "support": total,
        "summary": summarize(all_cells, total["registrations"]),
        "strata": reports,
    }


def control():
    def one(points, h=3, cap=99):
        events = [(0, 100, False, False), *[(t, p, off, False) for t, p, off in points]]
        c = empty()["minus_one"]
        classify(events, cap, c)
        return dict(zip(ARMS, next(iter(c[h]))[2:], strict=True))

    need(one([(H, 90, False)])["history"] == "first")
    need(one([(H, 90, False), (2 * H, 110, False)])["history"] == "silent")
    a = one([(H, 90, False), (3 * H - 1, None, True)])
    need(a["history"] == "silent" and a["no_rupture"] == a["lag"] == "blocked")
    a = one([(H, 90, False), (3 * H - 1, 91, False)])
    need(a["history"] == "first" and a["lag"] == "price_mismatch")
    a = one([(11 * H, 90, False)], 12)
    need(a["heartbeat"] == "unverified" and a["history"] == "silent")
    a = one([(8 * H, 110, False), (10 * H, 90, False)], 12)
    need(a["resaved"] == "unverified" and a["lag"] == "silent")
    a = one([(H, 110, False), (2 * H, 99, False)], cap=100)
    need(a["current"] == "silent" and a["history"] == "first")
    need(
        one([(H, 99, False), (2 * H, 100, False), (3 * H, 98, False)])["history"]
        == "later"
    )
    need(
        one(
            [
                (H, 99, False),
                (H + 1, None, True),
                (H + 2, None, False),
                (H + 3, 99, False),
            ]
        )["current"]
        == "unverified"
    )


def check(doc):
    control()
    exact(doc["sources"], sources())
    groups = doc["groups"]
    exact(sorted(groups), sorted(f"{y}-{f}" for y in YEARS for f in FUELS.values()))
    exact(doc, {"sources": sources(), "groups": groups, **combine(groups)})
    return doc


def measure():
    groups = {}
    for year in YEARS:
        support, data = raw(year)
        for f in FUELS.values():
            groups[f"{year}-{f}"] = {"support": support[f], "counts": pack(data[f])}
    return check({"sources": sources(), "groups": groups, **combine(groups)})


def read():
    raw_data = FILE.read_bytes()
    doc = json.loads(raw_data, object_pairs_hook=unique)
    need(canonical(doc) == raw_data and digest(raw_data) == PIN)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--replay", action="store_true")
    args.add_argument("--measure", action="store_true")
    opts = parser.parse_args()
    if opts.measure:
        result = measure()
        with FILE.open("xb") as out:
            out.write(canonical(result))
        print(digest(FILE.read_bytes()))
    else:
        result = read()
        if opts.replay:
            exact(measure(), result)
    print(result["support"])
    for cap, stats in result["summary"]["caps"].items():
        print(cap, stats["eligible"])
        for h in HOURS:
            record = stats["returns"][str(h)]
            print(
                h,
                "first,wrong",
                [
                    (m, record["arms"][m]["first"], record["arms"][m]["wrong"])
                    for m in ARMS
                ],
            )

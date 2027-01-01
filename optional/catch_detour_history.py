"""Match secondary product reads, primary feed outages and real retail changes."""

import argparse
import json
import re
from bisect import bisect_right
from datetime import timedelta
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from . import station_history as retail
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-detour-history.json"
PLAN = ROOT / "research/catch-detour-history-plan.ko.md"
PLAN_SHA = "0f2f8fffb4d8ba9988b31fe005fa81bd1b3cb17012992903ea32bda8d13c5329"
PIN = "dbe423d29f1b318f61b36fcf74a4823aebc51ff7acabdae178e0311072a9195f"
HOUR = 3600
WEEK = retail.WEEK
STARTS = ("02-03", "05-05", "08-04", "12-01")
LENGTHS = (6, 24, 72, 144)
WIDTH = {"current": 1, "two": 2, "four": 4, "eight": 8, "all": 0}
LEVELS = {"equal": 0, "below": 20}
VISITS = ("return", "middle")
ROW = re.compile(rb"<tr><td>([0-9T:-]{19})</td><td>([0-9]+)</td></tr>")
COST = ("html_body", "json_body", "html_http", "json_http")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    pin = f'PIN = "{PIN}"'.encode()
    need(raw.count(pin) == 1)
    return {
        "plan": PLAN_SHA,
        "analysis": digest(raw.replace(pin, b'PIN = ""')),
        "reader": digest(Path(retail.__file__).read_bytes()),
        "annual": retail.DIGEST,
        "credit": "Ministère de l’Économie, Prix des carburants, 2025, 2026-01-05",
        "origin": "https://www.prix-carburants.gouv.fr/rubrique/opendata/",
        "licence": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
        "changes": "Diesel and availability transitions, hypothetical query clocks. Counts only.",
    }


def training(key):
    return int(digest(("detour1/" + key).encode("ascii")), 16) % 5 == 0


def window(data, start):
    """Eligibility can be evaluated at registration, with no future prices."""
    stamps, changes, values = data
    i = bisect_right(changes, start)
    j = bisect_right(stamps, start)
    if not i or not values[i - 1] or not j or stamps[j - 1] < start - WEEK:
        return None
    end = start + 4 * WEEK
    stop = bisect_right(changes, end - 1)
    # Keep the actual clock of the initial state, not the subscription time.
    return tuple((changes[k], values[k] or 0) for k in range(i - 1, stop))


def panels():
    need(digest(retail.ARCHIVE.read_bytes()) == retail.DIGEST)
    cohorts = {name: [] for name in STARTS}
    counts = {"stations": 0, "diesel": 0, "selection": 0, "evaluation": 0}
    seen = set()
    with ZipFile(retail.ARCHIVE) as z, z.open("PrixCarburants_annuel_2025.xml") as raw:
        for _, place in ElementTree.iterparse(raw):
            if place.tag != "pdv":
                continue
            key = place.attrib["id"]
            need(key not in seen)
            seen.add(key)
            counts["stations"] += 1
            data = retail.trace(place)
            place.clear()
            if data is None:
                continue
            counts["diesel"] += 1
            chosen = training(key)
            counts["selection" if chosen else "evaluation"] += 1
            for name in STARTS[:1] if chosen else STARTS[1:]:
                rows = window(data, start_time(name))
                if rows:
                    cohorts[name].append(rows)
    return counts, cohorts


def start_time(name):
    return retail.instant(f"2025-{name}T00:00:00")


@lru_cache(maxsize=20000)
def iso(t):
    # The source stores local wall clocks without a timezone.
    days, rest = divmod(t, retail.DAY)
    hour, rest = divmod(rest, HOUR)
    minute, second = divmod(rest, 60)
    return (
        f"{retail.ORIGIN + timedelta(days=days)}T{hour:02d}:{minute:02d}:{second:02d}"
    )


@lru_cache(maxsize=20000)
def clock(when):
    t = retail.instant(when)
    need(iso(t) == when)
    return t


def encode(rows):
    values = [(iso(t), value) for t, value in rows]
    html = (
        "<table>"
        + "".join(f"<tr><td>{when}</td><td>{price}</td></tr>" for when, price in values)
        + "</table>"
    )
    return html.encode("ascii"), json.dumps(values, separators=(",", ":")).encode(
        "ascii"
    )


def decode(body, html):
    if html:
        need(body.startswith(b"<table>") and body.endswith(b"</table>"))
        at = 7
        rows = []
        while at < len(body) - 8:
            match = ROW.match(body, at)
            need(match is not None)
            rows.append([match[1].decode("ascii"), int(match[2])])
            at = match.end()
        need(at == len(body) - 8)
    else:
        rows = json.loads(body)
    need(type(rows) is list and rows)
    result = []
    for row in rows:
        need(type(row) is list and len(row) == 2)
        stamp, value = row
        need(type(stamp) is str and type(value) is int and value >= 0)
        t = clock(stamp)
        need(not result or result[-1][0] < t)
        result.append((t, value))
    return tuple(result)


def http(body, media, depth):
    request = (
        f"GET /diesel10/{depth:02d} HTTP/1.1\r\nHost: store.example\r\n"
        f"Accept: {media}\r\n\r\n"
    )
    response = (
        f"HTTP/1.1 200 OK\r\nContent-Type: {media}\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    )
    return (request + response).encode("ascii") + body


def paired(rows, depth):
    # No station identity, private threshold, future timestamp or truth label.
    html, compact = encode(rows)
    recovered = decode(html, True)
    need(recovered == decode(compact, False) == rows)
    sizes = (
        len(html),
        len(compact),
        len(http(html, "text/html", depth)),
        len(http(compact, "application/json", depth)),
    )
    return recovered, sizes


def primary(row):
    return len(b"data:" + encode((row,))[1] + b"\n\n")


def timeline(times, start, hours):
    """Intervals (left,right], with the second read at right in both arms."""
    need(hours in LENGTHS)
    for week in range(4):
        left = start + WEEK * week + 6 * HOUR
        right = left + hours * HOUR
        yield tuple(
            (t, bisect_right(times, t) - 1) for t in (left, (left + right) // 2, right)
        )


def episodes(rows, cap):
    """Label each currently active episode with its true start, independently of visits."""
    previous = 0
    active = None
    labels = []
    for stamp, price in rows:
        if not 0 < price <= cap:
            active = None
        elif previous > cap:
            active = stamp
        labels.append(active)
        previous = price
    return labels


def review(after, prior, cap, rows, latest):
    """Device side, on the paired decoded payload, without access to missed rows."""
    if not 0 < rows[-1][1] <= cap:
        return False
    if latest:
        return prior > cap
    for i in range(len(rows) - 2, -1, -1):
        _, value = rows[i]
        if not value:
            return False
        if value > cap:
            return rows[i + 1][0] > after
    return False


def blank():
    return {
        "watches": 0,
        "states": 0,
        "entries": dict.fromkeys(LEVELS, 0),
        "outages": {
            str(hours): {
                "delivered": 0,
                "sse_bytes": 0,
                "during": dict.fromkeys(LEVELS, 0),
                **{
                    mode: {
                        "calls": 0,
                        "bytes": {arm: dict.fromkeys(COST, 0) for arm in WIDTH},
                        **{
                            level: {
                                "same": 0,
                                "prior_low": 0,
                                "unsupported": 0,
                                "results": {
                                    arm: dict.fromkeys(
                                        (
                                            "hits",
                                            "fast",
                                            "same_hits",
                                            "added",
                                            "lost",
                                            "vs_double_added",
                                            "vs_double_lost",
                                            "vs_single_added",
                                            "vs_single_lost",
                                        ),
                                        0,
                                    )
                                    for arm in WIDTH
                                },
                            }
                            for level in LEVELS
                        },
                    }
                    for mode in VISITS
                },
            }
            for hours in LENGTHS
        },
    }


def observe(record, left, at, payloads, cap, prior, active, hits, fast, same):
    target = active is not None and active > left
    if target and 0 < prior <= cap:
        record["prior_low"] += 1
        if prior == payloads["current"][0][-1][1]:
            record["same"] += 1
            same.add(active)
    for key, (rows, _) in payloads.items():
        should = review(left, prior, cap, rows, key == "current")
        if key == "all":
            need(should == target)
        if not should:
            continue
        if not target:
            need(key == "current")
            record["unsupported"] += 1
            continue
        need(rows[-1][0] <= at and active <= rows[-1][0] and active not in hits[key])
        hits[key].add(active)
        if at - active < HOUR:
            fast[key] += 1


def score(raw, start, totals):
    times = [t for t, _ in raw]
    need(times[0] <= start and (len(times) == 1 or start < times[1]))
    need(times[-1] < start + 4 * WEEK and raw[0][1] > 0)
    amounts = [value for _, value in raw]
    need(all(a < b for a, b in pairwise(times)))
    fees = [primary(row) for row in raw]
    total_cost = sum(fees)
    totals["watches"] += 1
    totals["states"] += len(raw)
    truth = {}
    for level, delta in LEVELS.items():
        cap = amounts[0] - delta
        labels = episodes(raw, cap)
        truth[level] = cap, labels
        totals["entries"][level] += len(set(labels) - {None})
    cache = {}

    def packet(end):
        if end not in cache:
            found = {}
            slots = {}
            for key, depth in WIDTH.items():
                first = max(0, end - depth + 1) if depth else 0
                if first not in slots:
                    slots[first] = paired(raw[first : end + 1], depth)
                # If prefixes are identical, all paths use the same two-digit key length.
                found[key] = slots[first]
            cache[end] = found
        return cache[end]

    for length in LENGTHS:
        stats = totals["outages"][str(length)]
        stats["delivered"] += len(raw)
        stats["sse_bytes"] += total_cost
        for left, mid, right in timeline(times, start, length):
            a, b = left[1], right[1]
            stats["delivered"] -= b - a
            stats["sse_bytes"] -= sum(fees[a + 1 : b + 1])
            for level, (_, labels) in truth.items():
                stats["during"][level] += sum(
                    labels[j] == times[j] for j in range(a + 1, b + 1)
                )
            decisions = {}
            for mode, points in (
                ("return", (left, right)),
                ("middle", (left, mid, right)),
            ):
                visits = stats[mode]
                for _, end in points[1:]:
                    visits["calls"] += 1
                    for key, (_, sizes) in packet(end).items():
                        costs = visits["bytes"][key]
                        for name, n in zip(COST, sizes, strict=True):
                            costs[name] += n
                for level, (cap, labels) in truth.items():
                    record = visits[level]
                    hits = {key: set() for key in WIDTH}
                    fast = dict.fromkeys(WIDTH, 0)
                    same = set()
                    decisions[mode, level] = hits
                    for (t, prev), (at, end) in pairwise(points):
                        observe(
                            record,
                            t,
                            at,
                            packet(end),
                            cap,
                            amounts[prev],
                            labels[end],
                            hits,
                            fast,
                            same,
                        )
                    for key, found in hits.items():
                        row = record["results"][key]
                        row["hits"] += len(found)
                        row["fast"] += fast[key]
                        row["same_hits"] += len(found & same)
                        row["added"] += len(found - hits["current"])
                        row["lost"] += len(hits["current"] - found)
            for level in LEVELS:
                double = decisions["middle", level]["current"]
                for mode in VISITS:
                    for key, found in decisions[mode, level].items():
                        row = stats[mode][level]["results"][key]
                        single = decisions["return", level][key]
                        row["vs_double_added"] += len(found - double)
                        row["vs_double_lost"] += len(double - found)
                        row["vs_single_added"] += len(found - single)
                        row["vs_single_lost"] += len(single - found)


def choose(panel):
    targets = [s["return"]["equal"]["results"] for s in panel["outages"].values()]
    active = sum(r["all"]["hits"] for r in targets)
    if active:
        for key in ("two", "four", "eight"):
            if sum(r[key]["hits"] for r in targets) * 100 >= 99 * active:
                return key
    return None


def measure():
    sources_used = sources()
    counts, sets = panels()
    document = {"sources": sources_used, "cohorts": counts, "phases": {}}
    for name in STARTS:
        report = blank()
        for rows in sets[name]:
            score(rows, start_time(name), report)
        document["phases"][name] = report
        if name == STARTS[0]:
            document["choice"] = choose(report)
    return document


def summed(panels):
    """Sum only comparable occasions, keeping durations and private limits separate."""
    head, *rest = panels
    if isinstance(head, dict):
        return {key: summed([p[key] for p in panels]) for key in head}
    return head + sum(rest)


def shape(actual, expected):
    if isinstance(expected, dict):
        need(type(actual) is dict and actual.keys() == expected.keys())
        for key, sample in expected.items():
            shape(actual[key], sample)
    else:
        need(type(actual) is int and actual >= 0)


def validate(panel):
    shape(panel, blank())
    n = panel["watches"]
    prior = 0
    for length in LENGTHS:
        group = panel["outages"][str(length)]
        missing = panel["states"] - group["delivered"]
        need(prior <= missing <= panel["states"] - n)
        prior = missing
        need(group["sse_bytes"] >= group["delivered"])
        for j, mode in enumerate(VISITS, 1):
            sample = group[mode]
            need(sample["calls"] == j * 4 * n)
            for field in COST:
                values = [sample["bytes"][key][field] for key in WIDTH]
                need(values == sorted(values))
            for size in sample["bytes"].values():
                for media in ("json", "html"):
                    need(
                        size[media + "_http"] > size[media + "_body"] >= sample["calls"]
                    )
            for level in LEVELS:
                record = sample[level]
                outcomes = record["results"]
                active = outcomes["all"]["hits"]
                count = group["during"][level]
                need(record["same"] <= record["prior_low"] <= active <= count)
                need(count <= missing and count <= panel["entries"][level])
                held = [outcomes[k]["hits"] for k in WIDTH if k != "current"]
                need(held == sorted(held))
                simple = outcomes["current"]["hits"]
                double = group["middle"][level]["results"]["current"]["hits"]
                need(simple + record["prior_low"] <= active)
                need(simple + record["unsupported"] <= sample["calls"])
                need(outcomes["current"]["same_hits"] == 0)
                need(outcomes["all"]["same_hits"] == record["same"])
                for key, numbers in outcomes.items():
                    total = numbers["hits"]
                    need(numbers["fast"] <= total <= active)
                    need(numbers["same_hits"] <= min(record["same"], total))
                    first = group["return"][level]["results"][key]["hits"]
                    for label, anchor in (
                        ("", simple),
                        ("vs_double_", double),
                        ("vs_single_", first),
                    ):
                        added = numbers[label + "added"]
                        lost = numbers[label + "lost"]
                        need(added <= total and lost <= anchor)
                        need(total == anchor + added - lost)
                        need(anchor + added <= count)


def check(document):
    need(document.keys() == {"cohorts", "sources", "choice", "phases"})
    exact(document["sources"], sources())
    counts = document["cohorts"]
    need(counts["stations"] == 14420 and counts["diesel"] == 9712)
    need(counts["selection"] + counts["evaluation"] == counts["diesel"])
    reports = document["phases"]
    need(set(reports) == set(STARTS))
    for name in STARTS:
        validate(reports[name])
        available = counts["selection" if name == STARTS[0] else "evaluation"]
        need(0 < reports[name]["watches"] <= available)
    exact(document["choice"], choose(reports[STARTS[0]]))
    return document


def read():
    raw = FILE.read_bytes()
    result = json.loads(raw)
    need(raw == canonical(result) and digest(raw) == PIN)
    return check(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = check(measure())
        with FILE.open("xb") as stream:
            stream.write(canonical(data))
        print(digest(FILE.read_bytes()))
    else:
        data = read()
        if args.replay:
            exact(check(measure()), data)
    holdout = summed([data["phases"][name] for name in STARTS[1:]])
    print(data["choice"], holdout["watches"], holdout["entries"])

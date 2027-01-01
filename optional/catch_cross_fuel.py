"""Event-triggered replay of archived French diesel cuts with delayed rechecks."""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from . import catch_span_history as readings
from . import station_history as station
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-cross-fuel-plan.ko.md"
FILE = ROOT / "results/measured/catch-cross-fuel.json"
PLAN_SHA = "ead95eda2d03d8578d7c0f747f72b12acfe548cb3153e7aa11a6a60d74a0b1a6"
PIN = "5ef98663168eb072ff1537ecd3819a6694add25204ddb446ea46574c454a7b3c"
ARCHIVES = {
    "2025": "383379223bd43f9d28626e203b53fc01bb248e8f85dfe88e2bdd9830231345ad",
    "2024": "8849cbd5403f78d093c7092966414cc07ed61fec90f4bc896eeb46185044c347",
}
DAYS = {"2024": ("03-31", "10-27"), "2025": ("03-30", "10-26")}
SPAN = readings.WINDOW
DELAYS = (0, 900, 3600)
DISCOUNTS = (1, 5, 20)
ARMS = (*readings.ARMS, "two")
MODES = ("all", "automatic")
STATES = ("steady", "changed", "blocked")
COLUMNS = (
    "missed_ranges",
    "false_ranges",
    "missed_cuts",
    "false_cuts",
    "any_error_cuts",
)
TOTAL = (
    "stations",
    "ambiguous",
    "conflicting_rows",
    "bad_stops",
    "diesel",
    "considered",
    "boundary",
    "missing",
    "eligible",
    "sites",
    "multiple",
    "multiple_sites",
    "extra_pairs",
    "over_two",
)


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "script": digest(raw.replace(marker, b'PIN = ""')),
        "clock": digest(Path(station.__file__).read_bytes()),
        "reader": digest(Path(readings.__file__).read_bytes()),
        "archives": ARCHIVES,
        "credit": {
            "source": "Ministère de l’Économie, Prix des carburants, France. Annual 2024 and 2025 diesel prices and interruptions.",
            "url": "https://www.prix-carburants.gouv.fr/rubrique/opendata/",
            "license": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
            "changes": "Aggregated price-cut replay. Registration, deadlines, delays and private thresholds are hypothetical.",
        },
        "window_seconds": SPAN,
        "delay_seconds": list(DELAYS),
        "discount_cents_per_10l": list(DISCOUNTS),
        "arm_counts": list(COLUMNS),
        "fixed_counts": ["eligible", "missed", "false"],
    }


def trace(place, counts):
    """Both a zero quote and a dated closure break the reusable quote chain."""
    quotes = {}
    stops = Counter()
    for item in place.findall('./prix[@id="1"]'):
        need(item.get("nom") == "Gazole")
        t, p = (
            station.instant(item.attrib["maj"]),
            station.amount(item.attrib["valeur"]),
        )
        if quotes.setdefault(t, p) != p:
            counts["conflicting_rows"] += 1
    for item in place.findall('./rupture[@id="1"]') + place.findall("fermeture"):
        if not item.attrib:
            continue
        start = station.instant(item.attrib["debut"])
        stops[start] += 1
        if item.get("fin"):
            end = station.instant(item.attrib["fin"])
            if start >= end:
                counts["bad_stops"] += 1
            stops[end] -= 1
    if counts["conflicting_rows"] or counts["bad_stops"]:
        counts["ambiguous"] += 1
        return [], [], []
    updates, times, prices = [], [], []
    off = price = 0
    for t in sorted(stops.keys() | quotes.keys()):
        off += stops[t]
        need(off >= 0)
        if off:
            price = 0
        elif t in quotes:
            price = quotes[t]
            if price:
                updates.append(t)
        if not prices or prices[-1] != price:
            times.append(t)
            prices.append(price)
    return updates, times, prices


@lru_cache(maxsize=2)
def calendar(year):
    def midnight(y, day):
        return station.instant(f"{y}-{day}T00:00:00")

    return (
        midnight(year, "01-01"),
        midnight(int(year) + 1, "01-01"),
        tuple(midnight(year, day) for day in DAYS[year]),
    )


def safe_clock(t, year):
    start, end, edges = calendar(year)
    left, right = t - SPAN, t + DELAYS[-1]
    return (
        start <= left
        and right < end
        and all(right < at or left >= at + station.DAY for at in edges)
    )


def windows(data, year, report):
    """Use forward observations only to invalidate a stale packet during review."""
    updates, times, prices = data
    for i, (before, p) in enumerate(pairwise(prices), 1):
        if not before > p > 0:
            continue
        t = times[i]
        report["considered"] += 1
        if not safe_clock(t, year):
            report["boundary"] += 1
            continue
        left = t - SPAN
        j = bisect_right(times, left) - 1
        k = bisect_right(updates, left) - 1
        if j < 0 or k < 0 or updates[k] < left - station.WEEK or 0 in prices[j:i]:
            report["missing"] += 1
            continue
        # The initial amount is known at registration. Only later entries count.
        rows = ((-SPAN, prices[j]),) + tuple(
            (times[q] - t, prices[q]) for q in range(j + 1, i + 1)
        )
        state = []
        for lag in DELAYS:
            later = prices[i + 1 : bisect_right(times, t + lag)]
            state.append("blocked" if 0 in later else "changed" if later else "steady")
        yield rows, tuple(state)


def forward(rows, cap):
    """The original stream defines a strictly newer crossing than registration."""
    since = None
    for (_, old), (at, new) in pairwise(rows):
        if new > cap:
            since = None
        elif old > cap:
            since = at
    return since


def active(at, lag):
    return at is not None and at > lag - SPAN


def limits(rows):
    # Include the positive lower and upper tails. Counts have no budget weights.
    return sorted({1} | {p for _, p in rows})


def two_pairs(packet):
    """Post hoc variant. Send the latest pair and, if distinct, the maximum."""
    first, last = packet
    return [first, last[:4] + (last[-2:] if len(last) > 4 else [])]


def evaluate(rows):
    """Audit all change boundaries, then use those exact answers for fixed caps."""
    packets = readings.send(rows, -SPAN, 0)
    levels = len(packets["steps"][1][2:]) // 2
    need(levels >= 1)
    two = two_pairs(packets["steps"])
    caps = limits(rows)
    tests = []
    for c in caps:
        gold = forward(rows, c)
        prediction = [readings.receive(a, packets[a], c) for a in readings.ARMS]
        prediction.append(readings.receive("steps", two, c))
        need(prediction[5] == prediction[4] == gold)
        need(prediction[0] == prediction[1])
        need((prediction[3] is not None) == (gold is not None))
        need((prediction[-1] is not None) == (gold is not None))
        need(gold is None or prediction[3] <= prediction[-1] <= gold)
        tests.append((gold, prediction))
    fixed = [
        bisect_right(caps, max(1, rows[0][1] - discount)) - 1 for discount in DISCOUNTS
    ]
    out = []
    for lag in DELAYS:
        positives = [active(at, lag) for at, _ in tests]
        missed = [0] * len(ARMS)
        wrong = [0] * len(ARMS)
        calls = []
        for pos, (_, pred) in zip(positives, tests, strict=True):
            guesses = [active(at, lag) for at in pred]
            calls.append(guesses)
            for k, g in enumerate(guesses):
                if pos and not g:
                    missed[k] += 1
                elif g and not pos:
                    wrong[k] += 1
        outcomes = [
            [m, f, int(m > 0), int(f > 0), int(m + f > 0)]
            for m, f in zip(missed, wrong, strict=True)
        ]
        capscores = []
        for index in fixed:
            yes = positives[index]
            capscores.append(
                [
                    [int(yes), int(yes and not g), int(g and not yes)]
                    for g in calls[index]
                ]
            )
        out.append((len(caps), sum(positives), outcomes, capscores))
    return levels, out


def blank():
    base = {k: 0 for k in TOTAL}
    base["delay"] = {}
    for lag in DELAYS:
        row = {k: 0 for k in (*STATES, "multiple_steady", "ranges", "positive")}
        row["scores"] = {a: [0] * len(COLUMNS) for a in ARMS}
        row["fixed"] = {str(d): {a: [0, 0, 0] for a in ARMS} for d in DISCOUNTS}
        base["delay"][str(lag)] = row
    return base


def add(row, stat, n):
    """Score only summaries with a continuous, unchanged price through review."""
    ranges, pos, answers, fixed = stat
    row["ranges"] += ranges * n
    row["positive"] += pos * n
    for a, scores in zip(ARMS, answers, strict=True):
        target = row["scores"][a]
        for k, v in enumerate(scores):
            target[k] += v * n
    for d, table in zip(DISCOUNTS, fixed, strict=True):
        for a, scores in zip(ARMS, table, strict=True):
            target = row["fixed"][str(d)][a]
            for k, v in enumerate(scores):
                target[k] += v * n


def tally(year):
    source = ROOT / f"artifacts/station-prices/{year}.zip"
    need(digest(source.read_bytes()) == ARCHIVES[year])
    seen = set()
    result = {name: blank() for name in MODES}
    aggregate = Counter()
    with ZipFile(source) as z, z.open(f"PrixCarburants_annuel_{year}.xml") as file:
        for _, item in ElementTree.iterparse(file):
            if item.tag != "pdv":
                continue
            key = item.attrib["id"]
            need(key not in seen)
            seen.add(key)
            auto = item.find('./horaires[@automate-24-24="1"]') is not None
            local = Counter(stations=1)
            data = trace(item, local)
            item.clear()
            local["diesel"] = int(bool(data[0]))
            for rows, state in windows(data, year, local):
                local["eligible"] += 1
                local["sites"] = 1
                if max(p for _, p in rows) > rows[-2][1]:
                    local["multiple"] += 1
                    local["multiple_sites"] = 1
                # Group identical paths only after the station counts are known.
                aggregate[(rows, state, auto)] += 1
            for name in MODES if auto else MODES[:1]:
                for label, count in local.items():
                    result[name][label] += count
    for (rows, state, auto), n in aggregate.items():
        levels, statistics = evaluate(rows)
        need((levels > 1) == (max(p for _, p in rows) > rows[-2][1]))
        for name in MODES if auto else MODES[:1]:
            result[name]["extra_pairs"] += n * (levels - 1)
            result[name]["over_two"] += n * int(levels > 2)
            for lag, flag, stat in zip(DELAYS, state, statistics, strict=True):
                row = result[name]["delay"][str(lag)]
                row[flag] += n
                if flag == "steady":
                    row["multiple_steady"] += n * int(levels > 1)
                    add(row, stat, n)
    return result


def build():
    return {"sources": sources(), "years": {year: tally(year) for year in ARCHIVES}}


def validate(report):
    exact(report["sources"], sources())
    need(set(report) == {"sources", "years"} and set(report["years"]) == set(ARCHIVES))
    for annual in report["years"].values():
        need(set(annual) == set(MODES))
        for name, data in annual.items():
            need(0 <= data["over_two"] <= data["multiple"])
            need(data["extra_pairs"] >= data["multiple"] + data["over_two"])
            need(data["ambiguous"] <= data["bad_stops"] + data["conflicting_rows"])
            need(
                data["considered"]
                == data["eligible"] + data["boundary"] + data["missing"]
            )
            need(
                data["stations"] - data["ambiguous"]
                >= data["diesel"]
                >= data["sites"]
                >= data["multiple_sites"]
                >= 0
            )
            need(data["eligible"] >= data["multiple"] >= data["multiple_sites"])
            need(data["eligible"] >= data["sites"])
            if name == "automatic":
                need(all(0 <= data[k] <= annual["all"][k] for k in TOTAL))
            prior = data["eligible"]
            need(set(data["delay"]) == {str(lag) for lag in DELAYS})
            for lag in DELAYS:
                r = data["delay"][str(lag)]
                n = r["steady"]
                need(sum(r[k] for k in STATES) == data["eligible"])
                need(0 <= r["multiple_steady"] <= min(data["multiple"], n))
                need(0 <= n <= prior)
                prior = n
                if not lag:
                    need(
                        n == data["eligible"]
                        and r["multiple_steady"] == data["multiple"]
                    )
                need(n <= r["positive"] <= r["ranges"])
                need(r["scores"]["changed"] == r["scores"]["file"])
                for a in ARMS:
                    m, f, u, v, e = r["scores"][a]
                    need(
                        0 <= m <= r["positive"]
                        and 0 <= f <= r["ranges"] - r["positive"]
                    )
                    need(
                        0 <= u <= m and 0 <= v <= f and max(u, v) <= e <= min(u + v, n)
                    )
                    need((u == 0) == (m == 0) and (v == 0) == (f == 0))
                    if a in ("steps", "delta"):
                        need(m == f == 0)
                    if a in ("peak", "two"):
                        need(f == 0 and u <= r["multiple_steady"] and (lag or m == 0))
                    if a == "two":
                        need(u <= min(data["over_two"], r["scores"]["peak"][2]))
                    for d in DISCOUNTS:
                        total, lost, bad = r["fixed"][str(d)][a]
                        need(
                            total == r["fixed"][str(d)]["delta"][0] and 0 <= total <= n
                        )
                        need(
                            0 <= lost <= min(total, u) and 0 <= bad <= min(n - total, v)
                        )


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    data = json.loads(raw)
    need(raw == canonical(data))
    validate(data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = read()
    if args.replay:
        exact(build(), doc)
    for year, annual in doc["years"].items():
        data = annual["all"]
        print(
            year,
            data["eligible"],
            "eligible cuts,",
            data["multiple"],
            "multiple recent levels",
        )
        for lag, r in data["delay"].items():
            print(
                lag,
                "s steady",
                r["steady"],
                "arm error cuts",
                {k: v[-1] for k, v in r["scores"].items()},
            )

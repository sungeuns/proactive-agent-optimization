"""Pair receipt lags on the first qualifying French diesel cut per daily watch."""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from . import catch_cross_fuel as fuel
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-renew-postmark-data-plan.ko.md"
FILE = ROOT / "results/measured/catch-renew-postmark-data.json"
PLAN_SHA = "9ab17c4b8b86f8ddfd66416d1196e178b06e719adb8f7f7da633f41d8e4a98f6"
PIN = "49f4e734ddcbd4eaeff66b4fb15c641c736df806d43f71ecffe4d8cafc14d9fa"
ARCHIVES = {
    "2022": "8e800c702d46a54f3e2d81534180ae24f70bd92b095cbf8c2be8bca22a4a0da8",
    "2023": "940c1439c1f50fbc606fa31732d65db7a7edc670eca35de280c6e184a0031d0c",
    **fuel.ARCHIVES,
}
TRANSITIONS = {
    "2022": ("03-27", "10-30"),
    "2023": ("03-26", "10-29"),
    **fuel.DAYS,
}
DAY = fuel.station.DAY
WEEK = fuel.station.WEEK
LAGS = (10, 60, 300, 900, 3600)
PHASES = (0, 300)
DISCOUNT = 20
STABLE = 1800
TOTALS = (
    "stations",
    "automatic",
    "ambiguous",
    "conflicting_rows",
    "bad_stops",
    "diesel",
    "days",
    "missing",
    "above_budget",
    "interrupted",
    "unstable",
    "no_cut",
    "first",
    "sites",
    "minute_starts",
    "minute_ends_in_hour",
    "sites_changed_in_hour",
    "first_change_blocked",
    "first_change_over",
    "first_change_qualified",
)
STATES = ("exact", "repriced", "reentered", "over", "blocked")
EXTRA = ("back_same", "reentry_same", "first_exit_blocked", "first_exit_over")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "script": digest(raw.replace(marker, b'PIN = ""')),
        "plan": PLAN_SHA,
        "parser": digest(Path(fuel.__file__).read_bytes()),
        "clock": digest(Path(fuel.station.__file__).read_bytes()),
        "archives": ARCHIVES,
        "credit": {
            "source": "Ministère de l’Économie, Prix des carburants, France. Annual 2022 through 2025.",
            "url": "https://www.prix-carburants.gouv.fr/rubrique/opendata/",
            "license": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
            "changes": "Aggregated diesel price and outage replay. Watch rules and receipt times are hypothetical.",
        },
        "delay_seconds": list(LAGS),
        "batch_phase_seconds": list(PHASES),
        "discount_cents_per_10l": DISCOUNT,
        "stable_seconds": STABLE,
    }


@lru_cache(maxsize=4)
def bounds(year):
    local = fuel.station.instant
    return (
        local(f"{year}-01-01T00:00:00"),
        local(f"{int(year) + 1}-01-01T00:00:00"),
        tuple(local(f"{year}-{d}T00:00:00") for d in TRANSITIONS[year]),
    )


@lru_cache(maxsize=4)
def calendar(year):
    left, right, transitions = bounds(year)
    return tuple(
        d
        for d in range(left + 2 * WEEK, right - DAY, DAY)
        if all(not d - 2 * WEEK <= t <= d + DAY for t in transitions)
    )


def targets(history):
    """Freeze both cutoffs before inspecting anything after signup."""
    budget = history[0] - DISCOUNT
    if min(history[-2:]) <= budget:
        return None
    return min(budget, sorted(history[:-1])[2] - DISCOUNT)


def first(times, prices, start, next_index, limit):
    """No substitution if blocked or if the first opportunity lacks history."""
    for i in range(next_index, len(times)):
        if times[i] >= start + DAY:
            break
        if not prices[i]:
            return "interrupted", None
        if prices[i] <= limit:
            if times[i] - max(start, times[i - 1]) < STABLE:
                return "unstable", None
            return "first", i
    return "no_cut", None


def watches(data, year, counts):
    updates, times, prices = data
    left, right, _ = bounds(year)
    history = []
    indices = []
    for t in range(left, right, DAY):
        i = bisect_right(times, t)
        j = bisect_right(updates, t)
        fresh = i and j and updates[j - 1] >= t - WEEK
        history.append(prices[i - 1] if fresh else 0)
        indices.append(i)
    for t in calendar(year):
        counts["days"] += 1
        k = (t - left) // DAY
        window = history[k - 7 : k + 1]
        if 0 in window:
            counts["missing"] += 1
            continue
        limit = targets(window)
        if limit is None:
            continue
        counts["above_budget"] += 1
        state, i = first(times, prices, t, indices[k], limit)
        counts[state] += 1
        if i is not None:
            counts["sites"] = 1
            yield i, limit


def batch_lag(t, phase):
    return 600 - (t - phase) % 600 + 10


def score(times, prices, i, limit, lag):
    """A matching price at receipt alone cannot identify the original episode."""
    j = bisect_right(times, times[i] + lag, i + 1) - 1
    if j == i:
        return ("exact",)
    for k in range(i + 1, j + 1):
        if not 0 < prices[k] <= limit:
            exit_cause = "first_exit_over" if prices[k] else "first_exit_blocked"
            if prices[j] == prices[i]:
                return ("reentered", exit_cause, "reentry_same")
            if 0 < prices[j] <= limit:
                return ("reentered", exit_cause)
            return ("over" if prices[j] else "blocked", exit_cause)
    return ("repriced", "back_same") if prices[i] == prices[j] else ("repriced",)


def measure(times, prices, i, limit, counts, fixed, batch):
    t = times[i]
    counts["minute_starts"] += int(t % 60 == 0)
    # An absent next change only provides a lower bound on the duration.
    span = times[i + 1] - t if i + 1 < len(times) else None
    if span is not None and span <= LAGS[-1]:
        counts["sites_changed_in_hour"] = 1
        counts["minute_ends_in_hour"] += int(times[i + 1] % 60 == 0)
        p = prices[i + 1]
        if not p:
            counts["first_change_blocked"] += 1
        elif p > limit:
            counts["first_change_over"] += 1
        else:
            counts["first_change_qualified"] += 1
    for lag in LAGS:
        row = fixed[str(lag)]
        row.update(score(times, prices, i, limit, lag))
        row["shortened"] += int(span is None or span > lag + 60)
        row["lengthened"] += int(span is None or span > lag - 60)
    for phase in PHASES:
        batch[str(phase)].update(score(times, prices, i, limit, batch_lag(t, phase)))


def tally(year):
    source = ROOT / f"artifacts/station-prices/{year}.zip"
    need(digest(source.read_bytes()) == ARCHIVES[year])
    seen = set()
    counts = Counter(dict.fromkeys(TOTALS, 0))
    fixed = {
        str(lag): Counter(
            dict.fromkeys(STATES + EXTRA + ("shortened", "lengthened"), 0)
        )
        for lag in LAGS
    }
    batch = {str(phase): Counter(dict.fromkeys(STATES + EXTRA, 0)) for phase in PHASES}
    with ZipFile(source) as z, z.open(f"PrixCarburants_annuel_{year}.xml") as file:
        for _, item in ElementTree.iterparse(file):
            if item.tag != "pdv":
                continue
            key = item.attrib["id"]
            need(key not in seen)
            seen.add(key)
            counts["stations"] += 1
            if item.find('./horaires[@automate-24-24="1"]') is not None:
                local = Counter(automatic=1)
                data = fuel.trace(item, local)
                if data[0]:
                    local["diesel"] += 1
                    for i, limit in watches(data, year, local):
                        measure(*data[1:], i, limit, local, fixed, batch)
                counts.update(local)
            item.clear()
    return {"counts": counts, "fixed": fixed, "batch": batch}


def validate(year, table):
    c, fixed, batch = table["counts"], table["fixed"], table["batch"]
    need(set(c) == set(TOTALS))
    need(set(fixed) == set(map(str, LAGS)) and set(batch) == set(map(str, PHASES)))
    need(c["days"] == c["diesel"] * len(calendar(year)))
    need(c["stations"] >= c["automatic"] >= c["diesel"] + c["ambiguous"])
    need(c["days"] >= c["missing"] + c["above_budget"])
    need(
        c["above_budget"]
        == sum(c[k] for k in ("interrupted", "unstable", "no_cut", "first"))
    )
    n = c["first"]
    need(n >= c["sites"] >= c["sites_changed_in_hour"])
    for row in (*fixed.values(), *batch.values()):
        need(sum(row[k] for k in STATES) == n)
        need(
            row["back_same"] <= row["repriced"]
            and row["reentry_same"] <= row["reentered"]
        )
        need(
            row["first_exit_blocked"] + row["first_exit_over"]
            == n - row["exact"] - row["repriced"]
        )
    for row in (c, *fixed.values(), *batch.values()):
        need(all(type(v) is int and v >= 0 for v in row.values()))
    exact = alive = n
    for lag in LAGS:
        row = fixed[str(lag)]
        need(row["shortened"] <= row["exact"] <= row["lengthened"] <= n)
        need(row["exact"] <= exact and row["exact"] + row["repriced"] <= alive)
        exact, alive = row["exact"], row["exact"] + row["repriced"]
    need(
        n - exact
        == sum(
            c[k]
            for k in (
                "first_change_blocked",
                "first_change_over",
                "first_change_qualified",
            )
        )
    )
    need(c["minute_starts"] <= n and c["minute_ends_in_hour"] <= n - exact)
    for row in batch.values():
        need(fixed["900"]["exact"] <= row["exact"] <= fixed["10"]["exact"])


def encode(obj):
    return (
        json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode()


def verify(raw):
    need(digest(raw) == PIN)
    obj = json.loads(raw)
    need(encode(obj) == raw and obj["sources"] == sources())
    need(obj["years"].keys() == ARCHIVES.keys())
    for year, table in obj["years"].items():
        validate(year, table)
    return obj


def replay():
    years = {}
    for year in sorted(ARCHIVES):
        years[year] = tally(year)
        validate(year, years[year])
    return encode({"sources": sources(), "years": years})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", action="store_true", help="replay both pinned local archives"
    )
    args = parser.parse_args()
    raw = FILE.read_bytes()
    obj = verify(raw)
    if args.raw:
        need(replay() == raw)
    print("Raw replay matched" if args.raw else "Offline aggregate verified")
    for year, table in obj["years"].items():
        print(
            year,
            table["counts"]["first"],
            "first cuts,",
            [table["fixed"][str(lag)]["exact"] for lag in LAGS],
            "still exact",
        )


if __name__ == "__main__":
    main()

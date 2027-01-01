"""Measure the reach and cost of Bulletins on historical event times."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_bulletin_history_lead as lead
from . import catch_renew_watchlist_history as daily
from .catch_renew_bulletin_history_replay import (
    CAPS,
    PERIODS,
    WIDTHS,
    policies,
    simulate,
)
from .catch_renew_bulletin_history_stream import read
from .catch_renew_watchlist_history import need, prior, source

PLAN = daily.PLAN.with_name("catch-renew-bulletin-history-plan.ko.md")
PLAN_PIN = "898a1085e210cb5a650a89791e7e3609bd8f4fe7325edd25c94502fe9599f55b"
OUT = daily.OUT.with_name("catch-renew-bulletin-history.json")
PIN = "cdf397eb14c56a287df7d6859880f050b386dc63bc22b4326d592981eb4340ac"
AUDIT = {"crossings", "crossingDrops", "ambiguous", "alreadyActive", "enrolled"}
OUTCOMES = ("available", "unobserved", "expired", "changed", "closed")
RANK = {"first", "overflow", "coveredByFallback", "fallbackLost"}


def nonnegative(row):
    need(all(type(v) is int and v >= 0 for v in row.values()))


def verify_cohorts(data, old):
    aud = data["cohorts"]
    need(set(aud) == set(old["groups"]) and data["inputs"] == old["audit"])
    for group, obj in aud.items():
        nonnegative(obj)
        need(set(obj) <= AUDIT)
        counts = Counter(obj)
        need(counts["crossings"] == old["groups"][group]["audit"].get("events", 0))
        need(
            counts["crossings"]
            == counts["enrolled"] + counts["ambiguous"] + counts["alreadyActive"]
        )
        need(counts["crossingDrops"] <= counts["crossings"])
    grid = data["clocks"]
    need(grid.keys() == policies().keys())
    for k, tab in grid.items():
        need(aud.keys() == tab["groups"].keys())
        hits = 0
        for group, obj in tab["groups"].items():
            nonnegative(obj)
            need(obj.keys() <= set(OUTCOMES) | {"by60", "by300", "confirmed"})
            c = Counter(obj)
            need(sum(c[x] for x in OUTCOMES) == aud[group].get("enrolled", 0))
            need(c["confirmed"] <= c["available"])
            need(c["by60"] <= c["by300"] <= c["available"])
            if policies()[k].ttl <= 300:
                need(c["by300"] == c["available"])
            hits += c["available"]
        if hits:
            need(0 < tab["p50"] <= tab["p95"] < policies()[k].ttl)
        else:
            need(tab["p50"] is tab["p95"] is None)
    for group in aud:

        def n(k, g=group):
            return grid[k]["groups"][g].get("available", 0)

        need(n("60") >= n("300") >= n("900") >= n("3600"))
        need(n("300") >= n("post30") >= n("post300") >= n("sleep2"))
        need(n("300") >= n("resume") >= n("offline"))
        need(n("300") >= n("short300") >= n("short60"))
        need(n("60") >= n("s60p60") >= n("s60post30"))
        need(n("short300") >= n("s300miss"))
        need(n("s300p60") >= n("short300"))


def verify_boards(data):
    boards = data["boards"]
    need(set(boards) == set(map(str, WIDTHS)))
    for width, sheet in boards.items():
        limit = int(width) or data["products"]
        need(sheet["catalogs"] == (data["products"] + limit - 1) // limit)
        need(set(sheet["loads"]) == set(map(str, CAPS)))
        for cap, c in sheet["loads"].items():
            nonnegative(c)
            need(c["peakActive"] <= limit)
            for key, rows, overflow, extra, full in (
                (
                    "checks",
                    "bulletinRows",
                    "overflowChecks",
                    "extraRows",
                    "catalogRows",
                ),
                (
                    "syncChecks",
                    "syncBulletinRows",
                    "syncOverflow",
                    "syncExtraRows",
                    "syncCatalogRows",
                ),
            ):
                need(c[key] <= c[full] <= limit * c[key])
                need(c[rows] <= min(c[full], int(cap) * c[key]))
                need(c[overflow] <= c[key])
                need((int(cap) + 1) * c[overflow] <= c[extra] <= limit * c[overflow])
                if limit <= int(cap):
                    need(c[overflow] == 0)
        need(set(sheet["ranks"]) == set(map(str, PERIODS)))
        for period, grid in sheet["ranks"].items():
            need(grid.keys() == data["cohorts"].keys())
            for tag, ranks in grid.items():
                total = data["clocks"][period]["groups"][tag].get("available", 0)
                need(set(ranks) == set(map(str, CAPS)))
                prev = 0
                for cap in map(str, CAPS):
                    obj = Counter(ranks[cap])
                    need(obj.keys() <= RANK)
                    nonnegative(obj)
                    need(prev <= obj["first"] <= total)
                    need(total - obj["first"] <= obj["overflow"] <= total)
                    need(obj["fallbackLost"] <= obj["overflow"])
                    need(
                        total - obj["fallbackLost"]
                        <= obj["first"] + obj["coveredByFallback"]
                        <= total
                    )
                    if limit <= int(cap):
                        need(obj["overflow"] == 0)
                    prev = obj["first"]


def package(counts, markets):
    return {
        "credit": source.CREDIT,
        "files": counts,
        "inputs": source.FILES,
        "baseline": daily.PIN,
        "plan": PLAN_PIN,
        "markets": markets,
    }


def check():
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    baseline, _ = daily.check()
    data = prior.load(OUT, PIN)
    need(data == package(baseline["files"], data["markets"]))
    need(data["markets"].keys() == baseline["markets"].keys())
    for name, x in data["markets"].items():
        verify_cohorts(x, baseline["markets"][name])
        verify_boards(x)
    return data


def generate(folder):
    records, files = read(folder)
    return package(
        files, {n: simulate(n, v) for n, v in records.items()}
    ), lead.package(records, PIN)


def total(obj):
    return sum((Counter(v) for v in obj.values()), Counter())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="REES46_DIR")
    folder = parser.parse_args().raw
    doc = check()
    follow = lead.check(doc, PIN)
    if folder:
        need(generate(folder) == (doc, follow))
    cos = doc["markets"]["cosmetics"]
    print(
        "Period/lead/spread, timely observations, public polls, peak same-second successful requests"
    )
    for key, case in follow["markets"]["cosmetics"].items():
        row = total(case["groups"])
        print(key, row["hits"], row["polls"], case["peak"])
    print("Catalog registration", dict(total(cos["cohorts"])))
    print(
        "Eligibility after the next poll",
        json.dumps(
            {k: total(v["groups"])["available"] for k, v in cos["clocks"].items()}
        ),
    )
    for width, board in cos["boards"].items():
        item = board["loads"]["300"]
        print(
            width or "all",
            board["catalogs"],
            "catalogs,",
            item["peakActive"],
            "peak simultaneous rows,",
            item["overflowChecks"],
            "overflow reads",
        )


if __name__ == "__main__":
    main()

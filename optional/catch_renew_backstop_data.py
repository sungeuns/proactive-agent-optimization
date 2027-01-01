"""Compare spending a finite retry allowance on real cut times, with modeled outages."""

import argparse
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from . import catch_renew_postmark_data as price
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-renew-backstop-data-plan.ko.md"
FILE = ROOT / "results/measured/catch-renew-backstop-data.json"
PLAN_SHA = "a036769a594952b599eb401be1ca360a2687988d850cdc8aa0f2004b8a6822c3"
PIN = "b08e2753e56c4756ea84aeaeedb918d8daa3f8aba173ef803a9c3b8ce5687544"
BLOCKS = (600, 3600, 21600)
POSITIONS = 50
CREDIT_EVERY = 20
LIMITS = (5, 30)
CHECKS = (10, 60, 3600)
POLICIES = ("all", "blind", "failures", "ack5", "ack30", "noisy5", "noisy30")
FIELDS = ("sent", "redundant", "late", "available", "before_hour", "hidden", "denied")
STATES = ("exact", "repriced")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    script = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(script.count(marker) == 1)
    return {
        "script": digest(script.replace(marker, b'PIN = ""')),
        "plan": PLAN_SHA,
        "baseline": price.PIN,
        "archives": price.ARCHIVES,
        "credit": price.sources()["credit"]
        | {
            "changes": "Price histories aggregated by annual watch. Both delivery paths, outage calendars and retry costs are hypothetical."
        },
        "block_seconds": list(BLOCKS),
        "positions": POSITIONS,
        "credit_every": CREDIT_EVERY,
        "limits": list(LIMITS),
        "check_seconds": list(CHECKS),
        "holdout": "2025",
    }


def availability(times, prices, i, limit):
    # Only for scoring. A sender must not learn the following changes.
    flags = [price.score(times, prices, i, limit, lag)[0] in STATES for lag in CHECKS]
    need(flags[0] >= flags[1] >= flags[2])
    return sum(flags)


def arrivals(year, baseline):
    path = ROOT / f"artifacts/station-prices/{year}.zip"
    need(digest(path.read_bytes()) == price.ARCHIVES[year])
    events = []
    sites = set()
    watches = 0
    with ZipFile(path) as z, z.open(f"PrixCarburants_annuel_{year}.xml") as file:
        for _, item in ElementTree.iterparse(file):
            if item.tag != "pdv":
                continue
            site = item.attrib["id"]
            need(site not in sites)
            sites.add(site)
            if item.find('./horaires[@automate-24-24="1"]') is not None:
                counts = Counter()
                data = price.fuel.trace(item, counts)
                if data[0]:
                    for i, limit in price.watches(data, year, counts):
                        events.append(
                            (data[1][i], site, availability(*data[1:], i, limit))
                        )
                watches += counts["above_budget"]
            item.clear()
    need(len(sites) == baseline["counts"]["stations"])
    need(watches == baseline["counts"]["above_budget"])
    need(len(events) == len({(t, site) for t, site, _ in events}))
    return sorted(events)


def responses(slots, position):
    """Return candidate indices in receipt order without looking at prices."""
    missed = []
    noisy = []
    healthy = hidden = 0
    for j, slot in enumerate(slots, 1):
        if slot == position:
            missed.append(j)
            if len(missed) % 5:
                noisy.append(j)
            else:
                hidden += 1
        else:
            healthy += 1
            if not healthy % 100:
                noisy.append(j)
    return missed, noisy, hidden


def budget(indices, limit):
    """Accrue one credit per 20 sends, before the corresponding receipt."""
    balance = issued = 0
    chosen = []
    for i in indices:
        earned = i // CREDIT_EVERY
        balance = min(limit, balance + earned - issued)
        issued = earned
        if balance:
            balance -= 1
            chosen.append(i)
    return chosen


def evaluate(missed, selected, ages, hidden):
    """Each primary loss belongs to exactly one exclusion or scoring category."""
    used = missed.intersection(selected)
    alive = sum(ages[i - 1] >= 2 for i in used)
    return {
        "sent": len(selected),
        "redundant": len(selected) - len(used),
        "late": len(used) - alive,
        "available": alive,
        "before_hour": sum(ages[i - 1] == 2 for i in used),
        "hidden": hidden,
        "denied": len(missed) - hidden - len(used),
    }


def scenario(slots, position, ages):
    missed, noisy, hidden = responses(slots, position)
    lost = set(missed)
    n = len(slots)
    selections = {
        "all": (range(1, n + 1), 0),
        "blind": (range(CREDIT_EVERY, n + 1, CREDIT_EVERY), 0),
        "failures": (missed, 0),
    }
    for cap in LIMITS:
        selections[f"ack{cap}"] = (budget(missed, cap), 0)
        selections[f"noisy{cap}"] = (budget(noisy, cap), hidden)
    return {
        k: evaluate(lost, indices, ages, unseen)
        for k, (indices, unseen) in selections.items()
    }


def tally(events, left, block):
    slots = [(t - left) // block % POSITIONS for t, _, _ in events]
    ages = [age for _, _, age in events]
    totals = {policy: Counter() for policy in POLICIES}
    for p in range(POSITIONS):
        for name, row in scenario(slots, p, ages).items():
            out = totals[name]
            out.update(row)
            out["max_sent"] = max(out["max_sent"], row["sent"])
            out["max_denied"] = max(out["max_denied"], row["denied"])
    return totals


def expected(row, shared=0, *, hourly=False):
    """Mean annual additional opportunities over all primary and backup phases."""
    need(type(shared) is int and 0 <= shared <= 100)
    count = row["before_hour" if hourly else "available"]
    return Fraction(count * (100 - shared) * (POSITIONS - 1), 100 * POSITIONS**2)


def validate(table, baseline):
    n = baseline["counts"]["first"]

    def alive(lag):
        return sum(baseline["fixed"][str(lag)][k] for k in STATES)

    need(table["alive"] == [alive(lag) for lag in CHECKS])
    need(set(table["seconds"]) == set(map(str, BLOCKS)))
    for group in table["seconds"].values():
        need(set(group) == set(POLICIES))
        for name, row in group.items():
            need(set(row) == set(FIELDS) | {"max_sent", "max_denied"})
            need(all(type(x) is int and x >= 0 for x in row.values()))
            sent = row["sent"]
            used = row["available"] + row["late"]
            need(sent == used + row["redundant"])
            need(n == used + row["hidden"] + row["denied"])
            need(row["before_hour"] <= row["available"] <= alive(60))
            need(row["before_hour"] <= alive(60) - alive(3600))
            need(row["max_sent"] <= sent <= POSITIONS * row["max_sent"])
            need(row["max_denied"] <= row["denied"] <= POSITIONS * row["max_denied"])
            if name not in ("all", "failures"):
                need(row["max_sent"] <= n // CREDIT_EVERY)
            if not name.startswith("noisy"):
                need(row["hidden"] == 0)
            if name.startswith("ack"):
                need(row["redundant"] == 0)
        need(group["all"]["sent"] == n * POSITIONS)
        need(group["blind"]["sent"] == (n // CREDIT_EVERY) * POSITIONS)
        need(group["failures"]["sent"] == n)
        for k in ("all", "failures"):
            need(group[k]["available"] == alive(60))
            need(group[k]["before_hour"] == alive(60) - alive(3600))
        for prefix in ("ack", "noisy"):
            for k in ("sent", "available", "before_hour"):
                need(group[prefix + "30"][k] >= group[prefix + "5"][k])


def verify(raw):
    need(digest(raw) == PIN)
    obj = json.loads(raw)
    baseline = price.verify(price.FILE.read_bytes())["years"]
    need(price.encode(obj) == raw and obj["sources"] == sources())
    need(set(obj["years"]) == set(baseline))
    for year, table in obj["years"].items():
        validate(table, baseline[year])
    return obj


def replay():
    years = {}
    for year, baseline in sorted(
        price.verify(price.FILE.read_bytes())["years"].items()
    ):
        left = price.bounds(year)[0]
        events = arrivals(year, baseline)
        need(len(events) == baseline["counts"]["first"])
        table = {
            "alive": [sum(a >= i for _, _, a in events) for i in (1, 2, 3)],
            "seconds": {str(b): tally(events, left, b) for b in BLOCKS},
        }
        validate(table, baseline)
        years[year] = table
    return price.encode({"sources": sources(), "years": years})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", action="store_true", help="replay all four local source files"
    )
    args = parser.parse_args()
    raw = FILE.read_bytes()
    obj = verify(raw)
    if args.raw:
        need(replay() == raw)
    print("Raw replay matched" if args.raw else "Offline aggregate verified")
    for year, table in obj["years"].items():
        row = table["seconds"]["3600"]["ack30"]
        print(
            year,
            "ack30: modeled additional checks still eligible with independent loss",
            float(expected(row)),
        )


if __name__ == "__main__":
    main()

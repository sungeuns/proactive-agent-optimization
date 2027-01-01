"""Cost of scheduled recovery across eight local French diesel archives."""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from . import catch_renew_postmark_data as price
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-renew-handoff-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-handoff-data.json"
PLAN_SHA = "9e25c00fee112d9c14e2c01b960d0c59a0a40183e58b8439a550ca2acf51fb3d"
PIN = "e681a7c714de6b2e22151bbeb3887899f8bfa1aa900827e09a5b13fac86cf79b"
OLD = {
    "2018": "60f340cb6c9f6487216e1bbf3be77243462047d9b2a8ab9144f5c89630c9afcc",
    "2019": "376d5d84ade4ab3414b15aa1e2add5f8ea111a4d3b94373054559247729f1e21",
    "2020": "cbce27e265ab71d788ee5c0920b9a834acddaeb4b3253e5df33dbeaab3e690f2",
    "2021": "68667acb8cd08642e318683248401d909b894ce50210fe0b50923bf2f8eb2904",
}
DAYS = {
    "2018": ("03-25", "10-28"),
    "2019": ("03-31", "10-27"),
    "2020": ("03-29", "10-25"),
    "2021": ("03-28", "10-31"),
}
ARCHIVES = OLD | price.ARCHIVES
PERIODS = (30, 300, 900, 1800, 3000)
DELAY = 10


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "script": digest(raw.replace(marker, b'PIN = ""')),
        "baseline": price.sources(),
        "archives": ARCHIVES,
        "credit": price.sources()["credit"]
        | {
            "source": "Ministère de l’Économie, Prix des carburants, France. Annual 2018 through 2025.",
            "changes": "Annual diesel notice replay. Assumed 1000 integer units per euro for 2018–2021. Watch limits, feed, polling and delays are modeled.",
        },
    }


def until_exit(times, prices, i, limit):
    t = times[i]
    for j in range(i + 1, len(times)):
        if times[j] - t > 3600:
            break
        if not 0 < prices[j] <= limit:
            return times[j] - t
    return None


def tally(year):
    file = ROOT / f"artifacts/station-prices/{year}.zip"
    need(digest(file.read_bytes()) == ARCHIVES[year])
    seen = set()
    counts = Counter(above_budget=0, first=0, short=0, shortSites=0)
    brief = []
    with (
        patch.dict(price.TRANSITIONS, DAYS),
        ZipFile(file) as z,
        z.open(f"PrixCarburants_annuel_{year}.xml") as stream,
    ):
        for _, item in ElementTree.iterparse(stream):
            if item.tag != "pdv":
                continue
            key = item.attrib["id"]
            need(key not in seen)
            seen.add(key)
            if item.find('./horaires[@automate-24-24="1"]') is not None:
                if year in OLD:
                    for quote in item.findall('./prix[@id="1"]'):
                        value = quote.attrib["valeur"]
                        need(value.isascii() and value.isdecimal())
                        quote.set(
                            "valeur",
                            str(int(value) // 1000)
                            + "."
                            + str(int(value) % 1000).zfill(3),
                        )
                local = Counter(automatic=1)
                data = price.fuel.trace(item, local)
                if data[0]:
                    local["diesel"] += 1
                    for i, limit in price.watches(data, year, local):
                        span = until_exit(*data[1:], i, limit)
                        if span is not None:
                            brief.append((data[1][i], span))
                            local["short"] += 1
                            local["shortSites"] = 1
                counts.update(local)
            item.clear()
    counts["stations"] = len(seen)
    need(counts["short"] == len(brief))
    return dict(counts), brief


def losses(brief, period):
    # A notice recorded on a tick waits for the next tick. Deadline is exclusive.
    return [
        sum(period - (t - phase) % period + DELAY >= duration for t, duration in brief)
        for phase in range(period)
    ]


def summarize(c, brief):
    base = losses(brief, PERIODS[0])
    out = []
    for p in PERIODS:
        missed = losses(brief, p)
        extra = [v - base[i % len(base)] for i, v in enumerate(missed)]
        need(0 <= min(extra) <= max(extra) <= max(missed) <= len(brief))
        out.append(
            {
                "period": p,
                "missed": [min(missed), sum(missed), max(missed)],
                "additional": [min(extra), sum(extra), max(extra)],
                "allPass": max(extra) * 1000 <= c["first"],
                "shortPass": max(extra) * 10 <= len(brief) if brief else None,
            }
        )
    return {"counts": c, "schedules": out}


def encode(x):
    return (json.dumps(x, sort_keys=True, indent=2) + "\n").encode()


def generate():
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        groups = dict(zip(ARCHIVES, pool.map(tally, ARCHIVES), strict=True))
    totals = Counter()
    brief = []
    results = {}
    for year, (c, events) in groups.items():
        totals.update(c)
        brief.extend(events)
        results[year] = summarize(c, events)
    return encode(
        {
            "sources": sources(),
            "years": results,
            "combined": summarize(dict(totals), brief),
        }
    )


def verify(raw):
    need(digest(raw) == PIN)
    data = json.loads(raw)
    need(data["sources"] == sources() and set(data["years"]) == set(ARCHIVES))
    ref = json.loads(price.FILE.read_bytes())["years"]
    need(digest(price.FILE.read_bytes()) == price.PIN)
    counts = Counter()
    for year, v in data["years"].items():
        c = v["counts"]
        need(0 <= c["short"] <= c["first"] <= c["above_budget"] <= c["days"])
        counts.update(c)
        if year in ref:
            base = ref[year]
            need(
                all(
                    n == base["counts"][k]
                    for k, n in c.items()
                    if k not in ("short", "shortSites")
                )
            )
            need(
                c["short"]
                == sum(
                    base["fixed"]["3600"][k] for k in ("over", "reentered", "blocked")
                )
            )
    need(dict(counts) == data["combined"]["counts"])
    for i, p in enumerate(PERIODS):
        row = data["combined"]["schedules"][i]
        need(row["period"] == p)
        for k in ("additional", "missed"):
            need(
                row[k][1]
                == sum(v["schedules"][i][k][1] for v in data["years"].values())
            )
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    raw = OUT.read_bytes()
    data = verify(raw)
    if args.raw:
        need(raw == generate())
    print("Handoff archives", data["combined"]["counts"]["first"], digest(raw))


if __name__ == "__main__":
    main()

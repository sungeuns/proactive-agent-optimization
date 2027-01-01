"""Count immediate opportunities when published rows require K contiguous quotes."""

import argparse
from pathlib import Path

from . import lantern_latch_pulse_gap_window_overlap_partial_data as data
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

STEM = "lantern-latch-pulse-gap-window-overlap-partial"
PLAN = ROOT / "research" / (STEM + "-plan.ko.md")
FILE = ROOT / "results/measured" / (STEM + ".json")
PLAN_SHA = "49d1cf1795607a5ea23aa009eb7237d68a2dc15e80d176be98196b17c4ebe1cd"
SIZES = (1, 10, 100, 500)
LENGTHS = (2, 8, 33)
WEEK = (1 << data.HOURS) - 1
VISITS = WEEK ^ 3
BIT = {
    letter: str.maketrans("HL-", code)
    for letter, code in zip("HL-", ("100", "010", "001"), strict=True)
}


def attribution():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    files = [
        __file__,
        data.__file__,
        data.REDUCER,
        data.source.REDUCER,
        data.station.__file__,
        data.source.__file__,
        data.previous.__file__,
    ]
    return {
        "plan": PLAN_SHA,
        "code": {Path(p).name: digest(Path(p).read_bytes()) for p in files},
        "diesel": {
            "source": "https://www.prix-carburants.gouv.fr/rubrique/opendata/",
            "credit": "Ministère de l’Économie, des Finances et de la Souveraineté industrielle et numérique, prix des carburants, 2025.",
            "url": "https://donnees.roulez-eco.fr/opendata/annee/2025",
            "licence": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
            "changes": "Hourly threshold crossings and simulated availability from 16 weeks of prices, outages and closures. Anonymous aggregates only.",
            "archive": data.station.DIGEST,
        },
        "retail": data.previous.CREDIT
        | {
            "changes": "Hourly 2014 threshold crossings with stable shipping charges and simulated availability from comparable observations. Aggregates only."
        },
    }


def chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i : i + n]


def masks(row):
    high, low, gaps = (int(row[::-1].translate(BIT[letter]), 2) for letter in "HL-")
    return low & (high << 1) & VISITS, gaps


def visible(gaps, k):
    blocked = gaps
    for _ in range(k - 1):
        blocked = (blocked << 1) | gaps
    return WEEK & ~blocked


def count(sections, k):
    stats = dict.fromkeys(
        (
            "target",
            "partial",
            "return_loss",
            "absent_loss",
            "no_visible",
            "sections",
            "watched",
        ),
        0,
    )
    groups = {
        str(n): dict.fromkeys(("groups", "incomplete", "strict"), 0) for n in SIZES
    }
    for section in sections:
        stats["sections"] += 1
        stats["watched"] += len(section)
        items = []
        any_visible = 0
        for events, gaps in section:
            public = visible(gaps, k)
            both = public & (public << 1) & VISITS
            any_visible |= public
            stats["target"] += events.bit_count()
            stats["partial"] += (events & both).bit_count()
            stats["return_loss"] += (events & public & ~both).bit_count()
            stats["absent_loss"] += (events & ~public).bit_count()
            items.append((events, public, both))
        stats["no_visible"] += (VISITS & ~any_visible).bit_count()
        for n in SIZES:
            group = groups[str(n)]
            for part in chunks(items, n):
                group["groups"] += 1
                # Complete this hour and complete on both consecutive checks.
                whole = good = VISITS
                for _, pub, both in part:
                    whole &= pub
                    good &= both
                group["incomplete"] += (VISITS ^ whole).bit_count()
                group["strict"] += sum(
                    (events & good).bit_count() for events, _, _ in part
                )
    for group in groups.values():
        group["gained"] = stats["partial"] - group["strict"]
        need(group["gained"] >= 0)
    need(groups["1"]["gained"] == 0)
    need(
        stats["partial"] + stats["return_loss"] + stats["absent_loss"]
        == stats["target"]
    )
    return stats | {"groups": groups}


def panel(meta, shops):
    totals = data._counts(shops)
    exact({k: meta[k] for k in totals}, totals)
    sections = [
        section
        for shop in shops
        for section in chunks([masks(r) for r in shop if "-" not in r[:2]], 500)
    ]
    return {"source": meta, "windows": {str(k): count(sections, k) for k in LENGTHS}}


def collect():
    doc = {"sources": attribution()}
    for name, loader in (("diesel", data.diesel), ("retail", data.retail)):
        doc[name] = panel(*loader())
        print(name, doc[name]["source"], doc[name]["windows"]["8"], flush=True)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true", required=True)
    cli.parse_args()
    need(not FILE.exists())
    raw = canonical(collect())
    with FILE.open("xb") as out:
        out.write(raw)
    print(digest(raw))

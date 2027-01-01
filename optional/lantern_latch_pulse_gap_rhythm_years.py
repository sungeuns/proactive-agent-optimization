"""Evaluate the frozen four-week clock rule on two additional integer archives."""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from itertools import islice
from multiprocessing import get_context
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_rhythm as rhythm

base, field, source = rhythm.base, rhythm.field, rhythm.source
STEM = rhythm.STEM + "-years"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "011ca8d6cb95b5f94b34383d2be98e10e1ca199df014b640d70db32aa0cc6360"
PIN = "f66b9c46b532c90c09a466ae08c07a8410187e882bceb340ae7b704e7646629b"
YEARS = {
    "2018": "60f340cb6c9f6487216e1bbf3be77243462047d9b2a8ab9144f5c89630c9afcc",
    "2020": "cbce27e265ab71d788ee5c0920b9a834acddaeb4b3253e5df33dbeaab3e690f2",
}
FORMATS = {"2018": (1228649, 138, 5530), "2020": (1177545, 106, 4480)}
CREDIT = rhythm.CREDIT | {
    "archives": {
        year: {
            "url": "https://donnees.roulez-eco.fr/opendata/annee/" + year,
            "sha256": digest,
        }
        for year, digest in YEARS.items()
    },
    "changes": "Four-week rolling schedules on 2018 and 2020 French diesel notices. Original integers as simulated totals. The first 20 selected stations per year are a subset, no real alerts.",
}


def histories(year, support):
    for times, raw in field.histories(year, YEARS[year], support):
        yield times, rhythm.holdout.normalize(raw)


def sample(year):
    """The same 20 normalized paths used by the first catalog in the annual replay."""
    group = list(islice(histories(year, dict.fromkeys(field.SUPPORT, 0)), 20))
    require(len(group) == 20)
    return group


def totals(doc, k=1, outage=False, selected=tuple(YEARS), sample=False):
    if sample:
        doc = {"panels": {year: p["first20"] for year, p in doc["panels"].items()}}
    return rhythm.totals(doc, k, outage, selected)


def check_format(year, record):
    base.counts(record, ("three", "four", "minimum", "maximum"))
    require(
        (record["three"] + record["four"], record["minimum"], record["maximum"])
        == FORMATS[year]
    )


def price_format(year):
    path = source.ARCHIVE.with_name(year + ".zip")
    with path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == YEARS[year])
    with ZipFile(path) as z, z.open(f"PrixCarburants_annuel_{year}.xml") as stream:
        record = rhythm.holdout.units(stream)
    check_format(year, record)
    return record


def panel(year):
    fmt = price_format(year)
    support = dict.fromkeys(field.SUPPORT, 0)
    result = rhythm.blank()
    group = []
    for station in histories(year, support):
        group.append(station)
        if len(group) == 20:
            rhythm.batch(result, group)
            if result["counts"]["catalogs"] == 1:
                result["first20"] = deepcopy(result)
            group = []
    if group:
        rhythm.batch(result, group)
    return result | {"format": fmt, "support": support}


def check_subset(template, part, whole):
    """All measured values in a catalog are additive counts, including phases."""
    if isinstance(template, dict):
        require(
            type(part) is dict
            and type(whole) is dict
            and part.keys() == whole.keys() == template.keys()
        )
        for k, child in template.items():
            check_subset(child, part[k], whole[k])
    elif isinstance(template, list):
        require(
            type(part) is list
            and type(whole) is list
            and len(part) == len(whole) == len(template)
        )
        for leaves in zip(template, part, whole, strict=True):
            check_subset(*leaves)
    else:
        require(type(part) is type(whole) is int and 0 <= part <= whole)


def check_counts(p, stations):
    c = p["counts"]
    require(c["stations"] == stations and c["catalogs"] == (stations + 19) // 20)
    require(
        c["weeks"] == 20 * c["catalogs"] and c["episodes"] == c["close"] + c["ended"]
    )
    require(
        c["warmup_close"] <= c["warmup"] and c["episodes"] + c["warmup"] <= c["drops"]
    )
    require(c["public_empty"] <= c["private_empty"] <= c["weeks"])
    require(c["private_samples"] <= c["public_samples"] <= 4 * c["drops"])
    require(c["private_samples"] <= 4 * (c["episodes"] + c["warmup"]))
    for k in rhythm.BUDGETS:
        r = p["rows"][str(k)]
        for name, hist in r["phase_counts"].items():
            require(sum(hist) == c["weeks"] and hist[12 // k] >= c[name + "_empty"])
        for mode in rhythm.MODES:
            m = r[mode]
            require(m["requests"] == c["weeks"] * (7 * k + 1))
            # The evaluation covers exactly 140 days, hence 28 failed days.
            require(m["failed"] == (28 * k * c["catalogs"] if mode == "outage" else 0))
            for arm in m["fixed"] + [m[name] for name in rhythm.LEARNED]:
                rhythm.validate_arm(arm, c)
        for ok, lost in zip(
            r["ok"]["fixed"] + [r["ok"][n] for n in rhythm.LEARNED],
            r["outage"]["fixed"] + [r["outage"][n] for n in rhythm.LEARNED],
            strict=True,
        ):
            require(lost["found"] <= ok["found"] and lost["within3h"] <= ok["within3h"])


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA == doc["plan"])
    require(
        doc["credit"] == CREDIT
        and doc["reference"] == rhythm.PIN
        and doc["panels"].keys() == YEARS.keys()
    )
    for year, p in doc["panels"].items():
        require(set(p) == {"counts", "rows", "support", "first20", "format"})
        check_format(year, p["format"])
        s = p["support"]
        base.counts(s, field.SUPPORT)
        require(s["stations"] >= s["automatic"] >= s["diesel"] + s["invalid"])
        require(s["diesel"] == s["selected"] + s["no_fresh_start"] + s["interrupted"])
        require(s["selected"] >= 20)
        check_subset(
            rhythm.blank(), p["first20"], {"counts": p["counts"], "rows": p["rows"]}
        )
        check_counts(p, s["selected"])
        check_counts(p["first20"], 20)
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
        panels = dict(zip(YEARS, pool.map(panel, YEARS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": rhythm.PIN, "panels": panels}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    for year in YEARS:
        print(year, totals(data, selected=(year,)))

"""Exploratory enrollment weekday shift. Keep original thresholds and clocks."""

import argparse
import hashlib
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from . import mobile_timing as study
from . import station_history as fuel

OUTPUT = study.OUTPUT.with_name("mobile-timing-week.json")
MONTHS = ("2025-01", "2025-04", "2025-07", "2025-11")


def panels(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != fuel.DIGEST:
        raise ValueError("Pinned fuel archive required")
    groups = {i: {month: [] for month in MONTHS} for i in range(7)}
    watches = {i: Counter() for i in range(7)}
    ids = set()
    with (
        ZipFile(path) as zipfile,
        zipfile.open("PrixCarburants_annuel_2025.xml") as raw,
    ):
        for _, station in ElementTree.iterparse(raw):
            if station.tag != "pdv":
                continue
            if station.attrib["id"] in ids:
                raise ValueError("duplicate station")
            ids.add(station.attrib["id"])
            if station.find('./horaires[@automate-24-24="1"]') is not None:
                data = fuel.trace(station)
                if data:
                    for month, start in zip(MONTHS, fuel.BLOCKS, strict=True):
                        for week in range(4):
                            for day in range(7):
                                w = fuel.window(
                                    data, start + week * fuel.WEEK + day * fuel.DAY
                                )
                                if w is None:
                                    continue
                                watches[day][month] += 1
                                span = study.first(
                                    w.times, w.totals, w.ceiling, fuel.WEEK
                                )
                                if span:
                                    groups[day][month].append(span)
            station.clear()
    return watches, groups


def independent(training):
    """Bit sets over all actual lookup instants, not the interval index matrix."""
    masks = {}
    for i in range(1, 97):
        when = i * 6300 - 315
        masks[i] = sum(
            1 << k
            for k, x in enumerate(training)
            if x.start <= when and when + 315 <= x.stop
        )

    def grade(pair):
        a, b = pair
        return (masks[a] | masks[b]).bit_count(), b, -a

    return {
        k: max(pairs, key=grade)
        for k, pairs in (
            ("shifted", [(i, i + 48) for i in range(1, 49)]),
            ("last", [(i, 96) for i in range(1, 96)]),
            ("free", study.CANDIDATES),
        )
    }


def evaluate(month, spans, number, schedules):
    scores = {
        k: dict.fromkeys(
            ("first", "brief", "uncensored_brief", "won", "lost", "late", "early"), 0
        )
        for k in schedules
    }
    group = {
        "watches": number,
        "eligible": len(spans),
        "brief": 0,
        "uncensored_brief": 0,
        "late": 0,
    }
    for s in spans:
        brief = s.stop - s.start < fuel.WEEK // 8
        uncensored = brief and s.stop < fuel.WEEK
        late = s.start >= fuel.WEEK * 3 // 4
        group["brief"] += brief
        group["uncensored_brief"] += uncensored
        group["late"] += late
        baseline = study.instant(s, schedules["middle_end"], 300) is not None
        for k, pair in schedules.items():
            t = study.instant(s, pair, 300)
            row = scores[k]
            row["won"] += t is not None and not baseline
            row["lost"] += t is None and baseline
            if t is not None:
                row["first"] += 1
                row["brief"] += brief
                row["uncensored_brief"] += uncensored
                row["late"] += late
                row["early"] += t == pair[0] + 15
    return {"month": month, "group": group, "scores": scores}


def measure(path):
    watches, groups = panels(path)
    report = {}
    monday = None
    for day in range(7):
        training = groups[day][MONTHS[0]] + groups[day][MONTHS[1]]
        fitted = study.fit(training, fuel.WEEK)
        choices = independent(training)
        if any(tuple(fitted[k]["slots"]) != v for k, v in choices.items()):
            raise ValueError("inconsistent fit")
        choices["middle_end"] = (48, 96)
        schedules = {k: study.times(v, fuel.WEEK) for k, v in choices.items()}
        if monday is None:
            monday = schedules["free"]
        schedules["elapsed"] = monday
        schedules["weekday"] = tuple(
            sorted((t - day * fuel.DAY) % fuel.WEEK for t in monday)
        )
        report[str(day)] = {
            "schedules": {k: list(v) for k, v in schedules.items()},
            "train": {
                m: {"eligible": len(groups[day][m]), "watches": watches[day][m]}
                for m in MONTHS[:2]
            },
            "holdout": [
                evaluate(m, groups[day][m], watches[day][m], schedules)
                for m in MONTHS[2:]
            ],
        }
        print("weekday", day, flush=True)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--fuel", type=Path, required=True)
    study.write_or_compare(OUTPUT, measure(cli.parse_args().fuel))

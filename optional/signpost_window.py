"""Exploratory timing of observed views before a common hypothetical signup."""

import argparse
import json
from collections import Counter
from pathlib import Path

from tools.sale_times import require, unique

from . import signpost_transfer as prior
from .fold import digest

OUT = prior.OUT.with_name("signpost-window.json")
PIN = "0c739b06e80dac9489f106f5c205bb8c8ed9f264acb725baafa6054f29642073"
MINUTES = (30, 360, 1440, 2880)
RATES = prior.RATES


def count(lasts, end=prior.SIGNUP):
    ages = Counter(end - t for t in lasts)
    require(all(0 < age <= end for age in ages))
    # The observation interval includes the left boundary. A document with a
    # lifetime equal to that interval is already expired exactly at signup.
    return {
        "owners": sum(ages.values()),
        "within": [sum(n for age, n in ages.items() if age <= m * 60) for m in MINUTES],
        "boundary": [ages[m * 60] for m in MINUTES],
    }


def window(panel, views):
    people, daily, _ = panel
    enrolled = []
    for owner, times in views.items():
        cohort = prior.old.enroll({owner: people[owner]}, daily)
        if cohort:
            [(draw, _)] = cohort
            enrolled.append((draw, max(times)))
    return {
        str(rate): count(t for draw, t in enrolled if draw < rate) for rate in RATES
    }


def build(path):
    panels, counts = prior.old.panels(path)
    views = prior.views(path)
    require(digest(path) == prior.old.SHA)
    return {
        "source": prior.old.SHA,
        "reference": digest(prior.OUT),
        "data": counts,
        "minutes": list(MINUTES),
        "windows": {date: window(panel, views[date]) for date, panel in panels.items()},
    }


def totals(data, rate):
    rows = [w[str(rate)] for w in data["windows"].values()]
    return {
        "owners": sum(r["owners"] for r in rows),
        **{
            k: [sum(row[k][i] for row in rows) for i in range(len(MINUTES))]
            for k in ("within", "boundary")
        },
    }


def check(data):
    reference = prior.load()
    require(
        data["source"] == reference["source"] and data["reference"] == digest(prior.OUT)
    )
    require(data["minutes"] == list(MINUTES) and data["data"] == reference["data"])
    require(set(data["windows"]) == set(reference["windows"]))
    for date, group in data["windows"].items():
        require(set(group) == set(map(str, RATES)))
        for rate, r in group.items():
            base = reference["windows"][date][rate]
            require(
                set(r) == {"owners", "within", "boundary"}
                and r["owners"] == base["owners"]
            )
            last = 0
            for m, n, b in zip(MINUTES, r["within"], r["boundary"], strict=True):
                require(
                    type(n) is int
                    and type(b) is int
                    and last <= n - b <= n <= r["owners"]
                )
                if m in (360, 1440):
                    require(
                        n - b
                        >= r["owners"] - base["ttl"][str(m // 60)]["eager_owner_signup"]
                    )
                last = n
        require(
            all(
                a <= b
                for a, b in zip(
                    group["10"]["within"], group["100"]["within"], strict=True
                )
            )
        )
    require([totals(data, r)["owners"] for r in RATES] == [505, 5107])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electronics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.electronics:
        require(build(args.electronics) == data)
    print("Minutes before signup", MINUTES)
    for rate in RATES:
        print(rate, totals(data, rate))


if __name__ == "__main__":
    main()

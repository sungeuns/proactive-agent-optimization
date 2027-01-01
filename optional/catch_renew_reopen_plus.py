"""Verify the independent follow-up, including the old last-only control."""

import json
from pathlib import Path

from . import catch_renew_reopen as prior
from . import catch_renew_reopen_plus_app as build

ROOT, need, sha = prior.ROOT, prior.need, prior.sha
OUT = prior.OUT.with_name("catch-renew-reopen-plus.json")
PIN = "ad3445e4d82ab6d128f9a579aeb73147f90e59b078f512e64fe3c8a9e5ec333a"
RAW = "852757671172edf39dc88791ffc85549f67800c1f6681197d1536f3263e1d292"
SCENES = ("late", "missing", "silent", "late")


def sources():
    more = (
        "optional/catch_renew_reopen_plus_app.py",
        "optional/catch_renew_reopen_plus_live.py",
        "optional/catch_renew_reopen_plus_run.sh",
        "research/catch-renew-reopen-plus-plan.ko.md",
    )
    return {
        **prior.sources(),
        **{name: sha((ROOT / name).read_bytes()) for name in more},
    }


def capture(folder):
    f = Path(folder)
    raw = (f / "trial.json").read_bytes()
    d = json.loads(raw)
    need(sha(raw) == RAW)
    for i, c in enumerate(d["cases"]):
        need(json.dumps(c).encode() == (f / f"{i}.json").read_bytes())
    return {"inputs": sources(), "trial": d}


def audit(record):
    d = record["trial"]
    need(record["inputs"] == sources() and sha(json.dumps(d).encode()) == RAW)
    need(d["app"] == sha(build.package()) and d["versions"]["woocommerce"] == "11.4.1")
    need(d["initial"] == [1, 1, 0] and d["end"] == [0, 0, 0])
    need(tuple(c["scene"] for c in d["cases"]) == SCENES)
    by_card, by_hash = {}, {}
    head, prefix, previous = 0, prior.HEADER, 0
    results = []
    for i, c in enumerate(d["cases"]):
        rows, prefix, expected = prior.evidence(c, head, prefix, previous)
        prior.calibration(c["templates"], head + 4, by_card, by_hash)
        prior.ordering(c)
        docs = {}
        need(len(c["lanes"]) == len(prior.MODES))
        active = []
        for j, x in enumerate(c["lanes"]):
            need(x["mode"] == prior.MODES[(i + j) % len(prior.MODES)])
            row = prior.lane(c, x, i, rows, expected, docs, save_same=True)
            active.append(row)
        need(docs == c["pages"] and any(x["cart"] for x in active) == ("guest" in c))
        need(len({x["samples"] for x in active}) == 1)
        results.extend(active)
        head += len(rows)
        previous = c["truth"]["finish"]
    return results


def verified():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return audit(json.loads(data))


if __name__ == "__main__":
    print(prior.totals(verified()))

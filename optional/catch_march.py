"""Held-out, earlier price month. Keep both thresholds and the chosen policy."""

import argparse
from pathlib import Path
from unittest.mock import patch

from . import catch_spacing as trial
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = "9f8aedd20ff21fada5e075ad19009cd2bf22b1936a5b023f1c3c4b2e4fe6c7c1"
PIN = "994b895d95c16546a0e221e786afbc4bb72d0ccc6228350d48cb008fd82ffc2a"
FILE = ROOT / "results/measured/catch-march.json"
MONTH = "2024-03"
ARCHIVE = "d2de097404c76e995edb414c331af84e09726b66a1e40a3cd7f449eea8a542c9"
h = trial.h


def sources():
    need(digest((ROOT / "research/catch-march-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "parent": trial.PIN,
        "month": MONTH,
        "sha256": ARCHIVE,
        "replay": digest(code.replace(marker, b'PIN = ""')),
    }


def run():
    with (
        patch.dict(h.MONTHS, {MONTH: (31, ARCHIVE)}),
        patch.dict(h.spot.MONTHS, {MONTH: (31, ARCHIVE)}),
    ):
        # Same verified in-memory rows for regular and event-based schedules.
        raw = h.spot.read(MONTH)
        with patch.object(h.spot, "read", return_value=raw):
            ref = h.cloud(MONTH)
            rows = trial.replay(MONTH, ref)
    return {"sources": sources(), "meta": ref["meta"], "rows": rows}


def verdict(rows):
    base = rows["300"]
    choice = rows["two"]
    n = base["entries"]
    need(n == choice["entries"] and n > 0)
    return {
        "volume": choice["publications"] * 10 <= base["publications"],
        "score": (base["4"]["loss"] - choice["4"]["loss"]) * 100 <= 4 * 3600 * n,
    }


def read():
    trial.read()
    raw = FILE.read_bytes()
    doc = h.decode(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    exact(doc["sources"], sources())
    exact(doc["meta"]["sha256"], ARCHIVE)
    for n in ("1", "5"):
        rows = doc["rows"][n]
        exact(sorted(rows), sorted([*trial.seller.OFFSETS, "60", "300", "900"]))
        verdict(rows)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(run(), doc)
    for n, rows in doc["rows"].items():
        print(n, verdict(rows))

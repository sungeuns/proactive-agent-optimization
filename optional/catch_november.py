"""Repeat the held-out assessment on the next year's Zenodo release."""

import argparse
from pathlib import Path
from unittest.mock import patch

from . import catch_march as earlier
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

h = earlier.h
PLAN = "3561ef899e57517151c4dc68d48116b12a195e265fbed1f22e5b2db0687764e8"
PIN = "1e0c5807683d23540e41e6f493df7227fe908456a2aba5e47a301ce0ccc203ee"
FILE = ROOT / "results/measured/catch-november.json"
MONTH = "2025-11"
ARCHIVE = "cabf4ea4e866f950edadbfbfe8f676782ee5c4b3ef2e454ba9690da7ae9859dd"


def sources():
    need(digest((ROOT / "research/catch-november-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "parent": earlier.PIN,
        "month": MONTH,
        "sha256": ARCHIVE,
        "source": "https://zenodo.org/records/18249626",
        "credit": "Eric Pauley, AWS Spot Price History, CC BY 4.0. Filtered clock replay with hypothetical delays.",
        "replay": digest(code.replace(marker, b'PIN = ""')),
    }


def point(raw, month):
    # The later archive serializes the same UTC instant using a Z suffix.
    line = raw.rstrip()
    if line.endswith(b"Z"):
        line = line[:-1] + b"+00:00"
    return original(line, month)


original = h.spot.point


def run():
    files = {MONTH: (30, ARCHIVE)}
    with patch.dict(h.MONTHS, files), patch.dict(h.spot.MONTHS, files):
        with patch.object(h.spot, "point", point):
            raw = h.spot.read(MONTH)
        with patch.object(h.spot, "read", return_value=raw):
            panel = h.cloud(MONTH)
            rows = earlier.trial.replay(MONTH, panel)
    return {"sources": sources(), "meta": panel["meta"], "rows": rows}


def read():
    earlier.read()
    raw = FILE.read_bytes()
    doc = h.decode(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    exact(doc["sources"], sources())
    exact(doc["meta"]["sha256"], ARCHIVE)
    for n in ("1", "5"):
        rows = doc["rows"][n]
        exact(sorted(rows), sorted([*earlier.trial.seller.OFFSETS, "60", "300", "900"]))
        earlier.verdict(rows)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(run(), doc)
    for n, rows in doc["rows"].items():
        print(n, earlier.verdict(rows))

"""Paired self-timed display trials with a contested public quote."""

import argparse
import json

from tools import clock_kit
from tools.sale_times import require

from . import unsignalled_live as lab

OUT = lab.OUT.with_name("mismatch-live.json")
CAPTURE = lab.ROOT / "artifacts/clock-mismatch.json"
PAIRS = {
    f"{kind}-{period}-{lag}-{method}": (kind, period, lag, method, 300)
    for kind, period in (("line", 30), ("schema", 30), ("line", 7))
    for lag in (0, 30)
    for method in ("auto", "reconcile")
}


TRIAL = "82db195111ea5d71c4bca64afbdae46aba6b348ad594da6ca7e2ef96b3b758d0"


def verify(data, profiles=PAIRS):
    lab.check_changes(data, legacy=TRIAL)
    if profiles is not PAIRS:
        require(data["program"] == lab.digest(clock_kit.package()))
    for section in ("lanes", "starts", "stops"):
        require(tuple(data[section]) == tuple(profiles))
    require(len(data["screens"]) == len(data["calibration"]) == len(profiles))
    summary = {}
    for i, a in enumerate(profiles):
        row = lab.requests(a, data, profiles)
        screen = lab.frames(data, i, row["sent"])
        require(len(row["sent"]) == screen["hits"] and not screen["flags"])
        summary[a] = row | screen
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    measure = cli.parse_args().measure
    raw = (
        lab.measure(profiles=PAIRS, capture=CAPTURE)
        if measure
        else json.loads(OUT.read_bytes())
    )
    summary = verify(raw)
    if measure:
        OUT.write_bytes(lab.c.compact(raw) + b"\n")
    for arm, score in summary.items():
        print(arm, score["hits"], score["display"], score["quotes"], score["max_gap"])

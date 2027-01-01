"""Check the true permission deadline versus ending a six-poll command."""

import argparse
import json

from . import mismatch_live as trial
from . import unsignalled_live as lab

OUT = lab.OUT.with_name("mismatch-last.json")
CAPTURE = lab.ROOT / "artifacts/clock-last.json"
PAIRS = {
    f"{seconds}-{lag}-{method}": ("line", 30, lag, method, seconds)
    for seconds in (179, 209)
    for lag in (0, 7, 30)
    for method in ("auto", "last")
}


def verify(data):
    return trial.verify(data, PAIRS)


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

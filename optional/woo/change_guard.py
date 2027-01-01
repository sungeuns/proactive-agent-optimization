"""Prospective holdout after seeing failures in change-woo. Local fixture only."""

import argparse
import json

from optional.change_evidence import stats, verify

from . import change_trial as lab

OUT = lab.OUT.with_name("change-guard.json")
PROGRESS = lab.PROGRESS.with_name("change-guard-progress.json")
KEYS = ("dense", "adaptive", "retry", "blend", "guard", "copy", "standby", "pair")
# Same window length. Different sale starts, errors, and missing channels.
CASES = (
    ("quiet", 2, 4, 1, 1),
    ("late_change", 0, 1, 2, 1),
    ("noise", 1, 4, 3, 1),
    ("no_change", 4, 3, 4, 1),
    ("no_price", 4, 2, 3, 1),
    ("no_both", 3, 2, 3, 1),
    ("late_price", 5, 3, 3, 1),
    ("reversed", 0, 1, 3, 1),
    ("quiet", 5, 2, 4, 1),
    ("no_change", 1, 3, 2, 1),
    ("noise", 4, 1, 4, 1),
    ("duplicate", 3, 4, 3, 1),
    ("no_price", 5, 3, 4, 1),
    ("late_change", 3, 3, 4, 1),
    ("revoked", 0, 4, 3, 1),
    ("never", 2, 3, None, 0),
)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        lab.measure(False, cases=CASES, keys=KEYS, output=OUT, progress=PROGRESS)
    rows = verify(json.loads(OUT.read_bytes()), CASES, KEYS)
    for k in KEYS:
        print(k, *stats(rows, k))

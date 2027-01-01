"""Keep the stale-metadata control separate from the two prior screen trials."""

import argparse
import json

from tools.sale_times import require, unique

from . import beacon_frozen as lab
from . import beacon_review_check as check

RESULT = check.RESULT.with_name("beacon-frozen.json")


def record(name):
    return json.loads(lab.path(name).read_bytes(), object_pairs_hook=unique)


def report():
    lab.live.swift_faults.archive()
    cases = {}
    last = check.record("stock")["finish"]
    for name in lab.CASES:
        r = record(name)
        require(r["cart"]["at"] > last)
        cases[name] = check.verify(name, r, frozen=True)
        last = r["finish"]
    out = check.summarize(cases)
    out["combined_audit_ms"] = [0, 1500, 3000]
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    data = report()
    if cli.parse_args().write:
        RESULT.write_text(json.dumps(data, indent=2) + "\n")
    require(json.loads(RESULT.read_bytes(), object_pairs_hook=unique) == data)
    print(data["totals"])

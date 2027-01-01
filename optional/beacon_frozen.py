"""Stress a stale but reachable counter feed with independently refreshed public terms."""

import hashlib
import sys
from pathlib import Path

from tools import beacon, beacon_guard
from tools.sale_times import require

from . import beacon_follow as run
from . import beacon_live as live

MODES = run.MODES
PROBES = run.PROBES
TAGGED = run.TAGGED
shop = run.shop
check = run.check
CASES = ("steady", "rise", "reset", "fee", "late", "ended", "dearer", "stock")


def path(name):
    require(name in CASES)
    return live.swift_live.RAW / ("beacon-frozen-" + name + ".json")


def guard(policy, m):
    if m not in PROBES:
        return beacon.Receipt(policy, m)
    return beacon_guard.Review(policy, m, audit=m == "combined")


def digest():
    return hashlib.sha256(Path(beacon_guard.__file__).read_bytes()).hexdigest()


if __name__ == "__main__":
    live.measure(sys.argv[1:] or CASES, follow=sys.modules[__name__], stale=True)

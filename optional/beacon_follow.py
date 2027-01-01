"""Repeat the screen comparison with conditional verification on edit or outage."""

import hashlib
import sys
from pathlib import Path

from tools import beacon, beacon_review
from tools.sale_times import require

from . import beacon_live as live

MODES = beacon_review.MODES
TAGGED = beacon_review.TAGGED
PROBES = dict(zip(MODES[2:], ("terms", "terms2", "terms3"), strict=True))


def path(name):
    require(name in live.CASES)
    return live.swift_live.RAW / ("beacon-follow-" + name + ".json")


def digest():
    return hashlib.sha256(Path(beacon_review.__file__).read_bytes()).hexdigest()


def guard(policy, m):
    return (beacon_review.Review if m in PROBES else beacon.Receipt)(policy, m)


def shop(cart, folder):
    from . import beacon_terms

    return beacon_terms.store(cart, folder, ("cart", "html", *PROBES.values()))


def check(gate, lane, servers, mode, slot, result, read):
    from . import beacon_terms

    def lookup():
        before = live.now()
        data, n = beacon_terms.read(servers[PROBES[mode]])
        lane.setdefault("probes", []).append([slot, before, live.now(), 200, n, data])
        return data

    return gate.recheck(result, lambda: read(mode, slot), lookup)


if __name__ == "__main__":
    live.measure(sys.argv[1:] or tuple(live.CASES), follow=sys.modules[__name__])

"""Replay the previously measured virtual schedules with a second check at address dispatch."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import settle_limit as limit

from . import settle_mix as m

OUT = m.ROOT / "results/settle-limit.json"


def trial(case, profile, reserve):
    shop = m.Merchant(case, profile)
    host = m.Device(shop, "slack+guard")

    def owner(msg, check):
        if not host.owner(msg, check):
            return False
        return m.T + host.closed if msg["state"] == "wait-ready" else True

    with (
        TemporaryDirectory() as tmp,
        patch.object(m.s.c, "millis", lambda: m.T + shop.now),
        patch.object(m.s.h, "steady", lambda: shop.now),
    ):
        home = Path(tmp).resolve() / "watch"
        shop.now = -6000
        m.s.h.begin(home, m.d.POLICY, "address")
        shop.now = 0
        try:
            result = limit.tick(
                home, owner, reserve=reserve, factory=lambda _: shop, sleep=host.sleep
            )
        except ValueError:
            m.s.require(len(shop.traffic) == 5)
            result = {"state": "rejected", "alerts": []}
        shop.now += profile[-1]
        host.gate.deliver(result)
        return [
            len(shop.traffic),
            shop.starts[2] if len(shop.starts) > 2 else -1,
            host.shown,
        ]


def project(remeasure=False):
    source = json.loads(m.OUT.read_bytes())
    m.verify(source)
    result = {}
    for reserve in (-1, 0, 350, 410):
        totals = Counter()
        for case in m.CASES[len(m.FIRST) :]:
            for p, r in zip(
                source["profiles"],
                source["rows"][case.name]["slack+guard"],
                strict=True,
            ):
                close = sum(p[:2]) + 100 + case.width
                address = r[2]
                if reserve < 0 or address == -1:
                    calls, at, pick = r[1], address, r[4]
                else:
                    left = close - address
                    if left <= reserve:
                        calls, at, pick = 2, -1, 0
                    elif left <= p[2]:
                        calls, at, pick = 3, address, 0
                    elif left <= p[2] + p[3]:
                        calls, at, pick = 4, address, 0
                    else:
                        calls, at, pick = r[1], address, r[4]
                if remeasure and reserve >= 0:
                    actual = trial(case, p, reserve)
                    if actual != [calls, at, pick]:
                        raise ValueError(
                            (case.name, p, reserve, actual, [calls, at, pick])
                        )
                totals.update(
                    count=1,
                    late=int(at >= close),
                    addresses=int(at >= 0),
                    requests=calls,
                    hit=int(pick == 11),
                    wrong=int(pick == 10),
                    silent=int(not pick),
                )
        result[str(reserve)] = dict(totals)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--measure", action="store_true")
    flag = parser.parse_args().measure
    data = project(flag)
    if flag:
        OUT.write_bytes(m.s.c.compact(data) + b"\n")
    m.s.require(data == json.loads(OUT.read_bytes()))
    print(data)

"""Matched screen trials: visibility and recovery after a missed quantity change."""

import gzip
import sys
from itertools import product
from unittest.mock import patch

from tools import offerwatch_renew_lotsync as sync

from . import catch_renew_lotbell_capture as lab
from .catch_renew_cartbell_capture import ROOT, need, old

MODES = ("probe", "first", "repeat")
CHANNELS = ("html", "positive", "push", "sync")
SCHEDULE = {
    "normal": (280, 860),
    "repair": (280, 860),
    "late": (800, 340),
    "offline": (280, 860),
}
SWITCH = {
    "rule": ("separate", ("even", 0, 0), ("triple", 0, 0)),
    "hold": ("separate", ("open", 3, 0), ("open", 0, 0)),
    "pool": ("shared", ("open", 2, 0), ("open", 0, 0)),
}
SCENES = tuple(product(SCHEDULE, SWITCH, range(2), range(2)))
SKUS = list(lab.SKUS)
SOURCES = lab.sources
FILES = (
    "research/catch-renew-lotsync-plan.ko.md",
    "tools/offerwatch_renew_lotsync.py",
    "optional/catch_renew_lotsync_capture.py",
)


def sources():
    return SOURCES() | {k: old.lab.digest((ROOT / k).read_bytes()) for k in FILES}


def plan(mode):
    need(mode in MODES)
    scenes = list(enumerate(SCENES))
    if mode == "probe":
        scenes = [scenes[k] for k in (0, 2, 3, 13, 17, 29, 38)]
    rows = []
    for i, (kind, cause, left, right) in scenes[::-1] if lab.reverse(mode) else scenes:
        pool, blocked, allowed = SWITCH[cause]
        name = f"{kind}-{cause}-{left}{right}"
        lag = (0, 50, 90, 120)[(i // 4 + i % 4) % 4]
        a, b = (allowed if ok else blocked for ok in (left, right))
        normal = ("open", 0, 0)
        wait, rest = SCHEDULE[kind]
        for state, unit, delay, dwell in (
            (normal, 97000, lag, 0),
            (a, 96000, lag, 0),
            (b, 96000, lag, 840),
            (b, 96000, lag, wait),
            (normal, 97000, lag, rest),
            (normal, 97000, 0, 365),
        ):
            rows.append(
                (
                    [name, delay, dwell],
                    lab.prior.scenario(pool, 4, state, unit, ((2, 1),)),
                )
            )
    return rows


def project(verdict, price):
    if verdict == "review":
        return ["unknown", None, None, None]
    if verdict == "short":
        return ["limit", None, None, 0]
    need(verdict in ("possible", "over"))
    return ["count", price, 4000, 3]


class Stream:
    def __init__(self):
        self.pub = sync.Publisher("shop", SKUS)
        self.watches = [sync.Watch("shop", SKUS, 2, 1, 4000, 292000) for _ in range(2)]
        self.pos = None
        self.price = None

    def read(self, index, kind, at, seller):
        frame, changed = self.pub.publish(seller, at)
        price, other = frame["menu"]["units"]
        need(price == other)
        pos_read = price != self.price or self.pos in ("over", "possible")
        if pos_read:
            self.pos = lab.lot.choose(frame["menu"], SKUS, 2, 1, 4000, 292000)[
                "verdict"
            ]
        self.price = price
        push = changed and not (index % 6 == 2 and kind != "normal")
        repair = index % 6 == 3 and kind != "offline"
        out = [
            w.step(at, frame if push or (i and repair) else None)
            for i, w in enumerate(self.watches)
        ]
        bodies = [
            project(v, price) for v in (self.pos, out[0]["verdict"], out[1]["verdict"])
        ]
        return {
            "frame": frame,
            "changed": changed,
            "push": push,
            "repair": repair,
            "posRead": pos_read,
            "out": out,
            "bodies": bodies,
        }


def run(shop, agent, mode, market):
    stream = Stream()
    steps = plan(mode)
    seen = 0

    def local(r, key):
        nonlocal seen
        if key == "html":
            kind = steps[seen][0][0].split("-")[0]
            r["sync"] = stream.read(seen, kind, r["after"] // 1000, r["seller"])
            seen += 1
            return lab.local(r, key)
        return r["sync"]["bodies"][CHANNELS.index(key) - 1]

    with patch.multiple(lab.prior, plan=plan, CHANNELS=CHANNELS, local=local):
        rows = lab.prior.run(shop, agent, mode, market)
    need(seen == len(steps))
    return rows


def measure(mode):
    with patch.multiple(lab, sources=sources, run=run):
        return lab.measure(mode)


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-lotsync-{mode}.json.gz"


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        target = path(mode)
        need(not target.exists())
        doc = measure(mode)
        print(mode, doc["trial"]["stream"]["stats"], flush=True)
        if mode != "probe":
            buf = gzip.compress(old.lab.canonical(doc), mtime=0)
            with target.open("xb") as output:
                output.write(buf)
            print(mode, old.lab.digest(buf), flush=True)

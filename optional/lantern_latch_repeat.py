"""Pixel-level replay of first-copy loss. The shop trace is fixed and offline."""

import sys
import time
from contextlib import ExitStack
from unittest.mock import patch

from tools import lantern_latch_cancel as device

from . import lantern_latch_recall as source
from .lantern_latch_run import (
    FOCUS,
    PANELS,
    ROOT,
    base,
    need,
    now,
    prev,
    recorded,
    sprint,
)

MODES = ("receive", "retry", "lost", "timer")
DELAY = 40


def sources():
    return {"trace": source.PINS[1]} | {
        path: base.digest((ROOT / path).read_bytes())
        for path in (
            "tools/lantern_latch_cancel.py",
            "optional/lantern_latch_repeat.py",
            "research/lantern-latch-repeat-plan.ko.md",
            "optional/native_display.py",
        )
    }


def repeat(raw, latest, at, stamp, deadline):
    # Never transmit a superseded price map, and never extend any display.
    if at + DELAY <= stamp < deadline and device.f.encode(latest) == raw:
        return raw
    return None


def play(screens, i, row):
    board = row["map"]["board"]
    head = {"series": "ShopTrial", "item": 10, "sku": "LOC01", "seq": 2 * i + 1}
    raw = device.f.encode(board)
    need(all(s.state() == "blank" for s in screens))
    handles = {}
    data = {}
    start = now()
    for j, s in enumerate(screens):
        name = MODES[(i + j) % 4]
        data[name] = {"screen": j, "sent": now(), "samples": [], "copies": 0}
        handles[name] = s.send("99000", timeout=1100)
    saved = row["edit"][1]["done"]
    marker = start + saved - min(x["sent"] for x in row["arms"].values())
    due = marker + row["pulse"] - saved
    first = again = None
    while now() < start + 1260:
        for arm in data.values():
            screen = screens[arm["screen"]]
            arm["samples"].append([now(), screen.state(), now()])
        stamp = now()
        targets = ()
        wire = None
        if first is None and stamp >= due:
            first = stamp
            wire = raw
            targets = ("receive",)
        elif first is not None and again is None and stamp - first >= DELAY:
            again = stamp
            wire = repeat(raw, board, first, stamp, start + 1100)
            need(wire is not None)
            targets = ("receive", "retry")
        for name in targets:
            arm = data[name]
            arm["copies"] += 1
            if "close" not in arm and device.should_close(
                device.f.parse(wire), head, FOCUS, 99000
            ):
                arm["close"] = recorded(screens[arm["screen"]].close, handles[name])
        time.sleep(0.003)
    need(all(s.state() == "blank" for s in screens))
    return {
        "start": start,
        "marker": marker,
        "first": first,
        "again": again,
        "arms": data,
    }


def measure():
    doc = source.load(True)
    source.verify(doc, True)
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
    ):
        screens = [stack.enter_context(base.display.desktop()) for _ in MODES]
        for screen in screens:
            prev.calibrate(screen)
        records = [play(screens, i, row) for i, row in enumerate(doc["cases"])]
        need(sig == sources())
        return {
            "sources": sig,
            "templates": [s.templates for s in screens],
            "records": records,
        }


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())

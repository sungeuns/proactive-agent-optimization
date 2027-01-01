"""Replay equal remaining lifetimes on four isolated desktops, without a live shop."""

import tempfile
import time
from contextlib import ExitStack
from unittest.mock import patch

from . import lantern_route_feed as feed
from .lantern_route_run import FOCUS, PANELS, ROOT, base, canonical, need, prev

ARMS = ("html_current", "json_current", "html_pair", "json_pair")
CAP = 100000
clock = base.display.ms


def sources():
    return {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "research/lantern-route-screen-plan.ko.md",
            "research/lantern-route-feed-plan.ko.md",
            "optional/lantern_route_screen_run.py",
            "optional/lantern_route_feed.py",
            "optional/lantern_route_trial.py",
            "results/measured/lantern-route.json",
        )
    }


def decide(name, entries, code, last):
    fmt, mode = name.split("_")
    rows, _ = feed.read_table(entries, fmt)
    selected = [row for row in rows if row[0] <= code <= row[1]]
    if not selected:
        return last, None
    (match,) = selected
    total = match[3]
    hit = False
    if last is not None:
        hit = total <= CAP and (
            CAP < match[4] if mode == "pair" else last > CAP or total == CAP
        )
    return total, total if hit else None


def steps(record):
    previous = None
    for row in record["rows"]:
        msg = row["public"][1][0]
        here = msg["state"]
        if previous is None or msg["receipts"]:
            forms = {
                mode: feed.regions(previous, here, mode) for mode in ("current", "pair")
            }
            yield msg["seq"], forms, msg["expires"] - row["public"][2]
        previous = here


def measure():
    record = feed.trial.load()
    feed.trial.metrics(record)
    data = {"sources": sources(), "rounds": []}
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
    ):
        screens = [stack.enter_context(base.display.desktop()) for _ in ARMS]
        for screen in screens:
            prev.calibrate(screen)
        data["templates"] = [s.templates for s in screens]
        for group, code in enumerate(FOCUS):
            last = dict.fromkeys(ARMS)
            for i, (seq, forms, life) in enumerate(steps(record)):
                need(all(s.state() == "blank" for s in screens))
                start = clock()
                close = start + life
                arms = {}
                for index, s in enumerate(screens):
                    name = ARMS[(index + i + group) % 4]
                    form = forms[name.split("_")[1]]
                    last[name], offer = decide(name, form, code, last[name])
                    sent = clock()
                    if offer:
                        need(sent < close)
                        s.send(f"{code}-{offer}exact", timeout=720)
                    arms[name] = {
                        "desktop": index,
                        "sent": sent,
                        "amount": offer,
                        "frames": [],
                    }
                if i:
                    while True:
                        sample_start = clock()
                        for arm in arms.values():
                            s = screens[arm["desktop"]]
                            arm["frames"].append([clock(), s.state(), clock()])
                        if sample_start >= close + 100:
                            break
                        time.sleep(0.016)
                need(all(s.state() == "blank" for s in screens))
                data["rounds"].append(
                    {
                        "code": code,
                        "seq": seq,
                        "start": start,
                        "close": close,
                        "arms": arms,
                    }
                )
                print(code, seq, [arms[name]["amount"] for name in ARMS])
    need(data["sources"] == sources())
    return data


if __name__ == "__main__":
    output = measure()
    with tempfile.NamedTemporaryFile(
        prefix="ow-frames-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(output))
        print(f.name)

"""Only predefined offers in isolated Xvfb sessions. One stock Dunst slot per session."""

import json
import os
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import native_display as nd

LABELS = ("A", "B", "C", "AB", "AC", "BC", "ABC")
PRICES = {"A": 91000, "B": 82000, "C": 73000}
ARRIVAL = {"A": 0, "B": 100, "C": 250}
MODES = ("fifo", "instant", "priority", "idle", "native")
SCENES = {
    "long": (0, 2400, False),
    "short": (0, 1200, False),
    "busy": (500, 1200, False),
    "late": (850, 1200, False),
    "cancel": (500, 1200, True),
    "remove": (0, 1200, True),
}
CONFIG = (
    nd.CONFIG.replace(
        "notification_limit = 1", "notification_limit = 1\n    indicate_hidden = false"
    )
    .replace("font = Noto Sans CJK KR 16", "font = Noto Sans CJK KR 13")
    .replace("padding = 14", "padding = 8")
    .replace("line_height = 6", "line_height = 3")
    .replace('format = "%s\\n%b"', 'format = "%b"')
)
TICKS = range(-20, 2481, 10)


def now():
    return time.monotonic_ns() // 1000


def notify(s, label, ref=0, timeout=10000):
    import dbus

    s.check()
    other = label == "busy"
    app = "ClockLab" if other else "OfferWatch"
    body = "먼저 도착한 다른 알림"
    if not other:
        body = "\n".join(
            f"OW-{k}   ·   배송 포함   {price + int(label == 'wrong' + k):,}원"
            if k in label or label.startswith("wrong")
            else "—"
            for k, price in PRICES.items()
        )
    return int(
        s.notify.Notify(
            app,
            dbus.UInt32(ref),
            "",
            app,
            body,
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(timeout),
            timeout=2,
        )
    )


def calibrate(s):
    blank = s.stable()
    s.templates[blank] = "blank"
    for label in (*LABELS, "busy", "wrongA", "wrongB", "wrongC"):
        key = notify(s, label)
        current = s.stable(blank)
        nd.must(current not in s.templates, "hidden or indistinguishable row")
        s.templates[current] = label
        s.close(key)
        nd.must(s.stable(current) == blank, "residual frame")


class Lane:
    def __init__(self, s, mode, scene, start):
        self.s, self.mode, self.start = s, mode, start
        self.release, close, self.withdraw = SCENES[scene]
        self.ends = {"A": 2400, "B": 2400, "C": close}
        self.events = []
        self.frames = []
        self.refs = {}
        self.handled = set()
        self.active = {}
        self.last_poll = -100
        self.group = 0
        if self.release:
            self.issue("busy")

    def stamp(self):
        return now() - self.start

    def issue(self, label, ref=0):
        before = self.stamp()
        key = notify(
            self.s,
            label,
            ref,
            700 if self.mode in ("fifo", "native") and label != "busy" else 10000,
        )
        self.events.append([before, self.stamp(), "edit" if ref else "new", label, key])
        nd.must(key > 0 and (not ref or key == ref), "replacement identity")
        self.refs[label] = key
        return key

    def close(self, label, ref=None):
        before = self.stamp()
        key = ref if ref is not None else self.refs.pop(label)
        self.s.close(key)
        self.events.append([before, self.stamp(), "close", label, key])

    def empty(self, t):
        if t - self.last_poll < 30:
            return False
        self.last_poll = t
        before = self.stamp()
        data = self.s.properties.GetAll(nd.COMMANDS, timeout=2)
        state = [int(data[k]) for k in ("paused", "displayedLength", "waitingLength")]
        self.events.append([before, self.stamp(), "poll", *state])
        return not any(state)

    def step(self):
        t = self.stamp() // 1000
        if self.release and t >= self.release and "busy" in self.refs:
            self.close("busy")
        if t < 0:
            return
        stop = {k for k in ARRIVAL if t >= self.ends[k] - 60}
        if self.withdraw and t >= 400:
            stop.add("B")
        pending = [
            k
            for k, at in ARRIVAL.items()
            if at <= t and k not in stop and k not in self.handled
        ]
        if self.mode == "fifo":
            for k in pending:
                self.issue(k)
                self.handled.add(k)
            for k in sorted(stop):
                if k in self.refs:
                    self.close(k)
            return

        prior = "".join(sorted(self.active))
        if self.mode == "native":
            if self.withdraw and t >= 400:
                self.active.pop("B", None)
            for k in pending:
                self.active[k] = self.ends[k] - 60
                self.handled.add(k)
            if self.active and t >= min(self.active.values()):
                self.active.clear()
            self.redraw(prior)
            return
        for k, end in list(self.active.items()):
            if t >= end or k in stop:
                del self.active[k]
                if self.mode == "priority":
                    self.close(k)
        if self.mode in ("idle", "priority"):
            pending = [k for k in pending if self.ends[k] - t >= 600]
            if (
                pending
                and not self.active
                and not (prior and self.mode == "idle")
                and not self.empty(t)
            ):
                pending = []
        if self.mode == "priority":
            if pending and not self.active:
                k = min(pending, key=lambda k: self.ends[k])
                self.handled.add(k)
                self.issue(k)
                self.active[k] = t + 700
            return

        for k in pending:
            self.handled.add(k)
            self.active[k] = (ARRIVAL[k] if self.mode == "instant" else t) + 700
        self.redraw(prior)

    def redraw(self, prior):
        label = "".join(sorted(self.active))
        if prior != label:
            if label:
                self.group = self.issue(label, self.group)
            else:
                self.close("panel", self.group)
                self.group = 0

    def sample(self):
        before = self.stamp()
        label = self.s.state()
        self.frames.append([before, self.stamp(), label])


def trial(desks, scene, rep):
    start = now() + 80000
    lanes = [
        Lane(desks[(i + rep) % len(MODES)], m, scene, start)
        for i, m in enumerate(MODES)
    ]
    for tick in TICKS:
        time.sleep(max(0, (start + tick * 1000 - now()) / 1e6))
        for lane in lanes[rep:] + lanes[:rep]:
            lane.step()
        for lane in lanes:
            lane.sample()
    return {
        "scene": scene,
        "rep": rep,
        "lanes": {
            lane.mode: {"events": lane.events, "frames": lane.frames} for lane in lanes
        },
    }


def main():
    nd.must(
        Path.cwd() == Path("/lab")
        and not Path("/home").exists()
        and not Path("/run/user").exists()
        and not any(
            k in os.environ
            for k in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")
        )
        and socket.if_nameindex() == [(1, "lo")],
        "private lab required",
    )
    os.umask(0o077)
    old = nd.child

    def prepared(args, env):
        if Path(args[0]).name == "dunst":
            subprocess.run(
                ["/usr/bin/fc-list"],
                env=env,
                stdout=subprocess.DEVNULL,
                timeout=10,
                check=True,
            )
        return old(args, env)

    with ExitStack() as stack:
        with patch.object(nd, "CONFIG", CONFIG), patch.object(nd, "child", prepared):
            desks = [stack.enter_context(nd.desktop()) for _ in MODES]
        versions = [str(s.notify.GetServerInformation(timeout=2)[2]) for s in desks]
        for s in desks:
            calibrate(s)
        traces = (
            [trial(desks, "busy", 0), trial(desks, "cancel", 1)]
            if sys.argv[1:] == ["--smoke"]
            else [trial(desks, scene, rep) for rep in range(3) for scene in SCENES]
        )
        print(
            json.dumps(
                {
                    "dunst": versions,
                    "templates": [s.templates for s in desks],
                    "trials": traces,
                }
            )
        )


if __name__ == "__main__":
    main()

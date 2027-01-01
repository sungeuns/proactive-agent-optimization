"""Observe only synthetic Dunst displays on four private Xvfb desktops."""

import json
import os
import select
import socket
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import native_display as nd


def us():
    return time.monotonic_ns() // 1000


def reply(data):
    print(json.dumps(data, separators=(",", ":")), flush=True)


def trial(screens, start):
    frames = []
    events = {}
    current = b""
    tick = us()
    nd.must(start <= tick < start + 100000, "clock origin")
    while True:
        t = us()
        if t >= tick:
            row = []
            for s in screens:
                before = us()
                name = s.state()
                row.append([before, us(), name])
            frames.append(row)
            tick = max(tick + 15000, us() + 100)
            if t >= start + 1570000:
                break
        if not select.select([0], [], [], max(0, (tick - us()) / 1e6))[0]:
            continue
        block = os.read(0, 2048)
        nd.must(block and len(current) + len(block) < 4096, "sink closed")
        current += block
        while b"\n" in current:
            line, current = current.split(b"\n", 1)
            data = json.loads(line)
            identity, amount, sku, called = data
            nd.must(
                1 <= identity <= 4
                and amount == 89000
                and sku == ("OW-B" if identity == 4 else "OW-A"),
                "wrong label",
            )
            nd.must(identity not in events and start <= called <= us(), "duplicate")
            begin = us()
            ref = screens[identity - 1].send("exact" + str(identity), 820)
            events[identity] = [called, begin, us(), ref]
    for i, s in enumerate(screens, 1):
        if i in events and s.state() != "blank":
            s.close(events[i][-1])
    nd.must(
        all(s.templates.get(s.stable()) == "blank" for s in screens), "screen not blank"
    )
    nd.must(not current, "partial")
    return {"start": start, "events": events, "frames": frames}


def main():
    nd.must(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and Path.cwd() == Path("/lab")
        and not any(
            k in os.environ
            for k in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")
        ),
        "isolated rendering required",
    )
    os.umask(0o077)
    child = nd.child

    def warm(argv, env):
        if Path(argv[0]).name == "dunst":
            subprocess.run(
                ["/usr/bin/fc-list"],
                env=env,
                check=True,
                stdout=subprocess.DEVNULL,
                timeout=10,
            )
        return child(argv, env)

    with ExitStack() as stack, patch.object(nd, "child", warm):
        screens = [stack.enter_context(nd.desktop()) for _ in range(4)]
        for i, s in enumerate(screens, 1):
            sku = "OW-B" if i == 4 else "OW-A"
            for k, price in [("exact", 89000), ("wrong", 89001)]:
                nd.PANEL[k + str(i)] = (
                    "OfferWatch   /   " + sku,
                    f"할인   ·   배송비 포함 {price:,}원",
                )
            blank = s.stable()
            s.templates[blank] = "blank"
            for kind in ("exact", "wrong", "exact"):
                ref = s.send(kind + str(i))
                h = s.stable(blank)
                nd.must(s.templates.setdefault(h, kind) == kind, "display collision")
                s.close(ref)
                nd.must(s.stable(h) == blank, "bad reference")
            nd.must(len(s.templates) == 3, "calibration")
        reply([s.templates for s in screens])
        while True:
            raw = os.read(0, 128)
            if not raw:
                break
            start = json.loads(raw)
            if start == 0:
                break
            reply(trial(screens, start))


if __name__ == "__main__":
    main()

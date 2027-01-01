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
    frames, events = [], []
    active = {}
    current = b""
    tick = us()
    while True:
        t = us()
        if t >= tick:
            row = []
            for s in screens:
                before = us()
                state = s.state()
                row.append([before, us(), state])
            frames.append(row)
            tick = max(tick + 10000, us() + 100)
            nd.must(t - start < 150000000, "display trial timeout")
        if not select.select([0], [], [], max(0, (tick - us()) / 1e6))[0]:
            continue
        block = os.read(0, 2048)
        nd.must(block and len(current) + len(block) < 4096, "broken stream")
        current += block
        while b"\n" in current:
            line, current = current.split(b"\n", 1)
            data = json.loads(line)
            if data == ["end"]:
                nd.must(not current, "partial record")
                for i, (_, ref) in active.items():
                    if screens[i - 1].state() != "blank":
                        screens[i - 1].close(ref)
                return {"frames": frames, "events": events}
            kind, amount, entry, called = data
            i = amount if kind == "close" else kind
            nd.must(1 <= i <= 4 and start <= called <= us(), "unexpected display")
            s = screens[i - 1]
            begin = us()
            if kind == "close":
                prev = active.pop(i, None)
                if prev is not None:
                    nd.must(prev[0] == entry, "stale withdrawal")
                    s.close(prev[1])
                ref = prev[1] if prev else None
            else:
                nd.must(i not in active and amount == 100000, "unverified offer")
                ref = s.send("exact" + str(i), 2100)
                active[i] = (entry, ref)
            events.append([*data, begin, us(), ref])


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
            sku = "OW-Q"
            for k, price in [("exact", 100000), ("wrong", 100001)]:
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

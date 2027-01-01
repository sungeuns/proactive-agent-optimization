"""Collect sales and withdrawals on four private Xvfb desktops."""

import json
import os
import select

from . import catch_renew_readycast_visual_live as previous
from .catch_renew_readycast_visual_live import nd, us


def trial(screens, start):
    frames = []
    events = {}
    closes = {}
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
            if identity == "close":
                number = amount
                nd.must(number not in closes, "double close")
                before = us()
                if number in events:
                    screens[number - 1].close(events[number][-1])
                closes[number] = [sku, called, before, us()]
                continue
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
    return {"start": start, "events": events, "closes": closes, "frames": frames}


if __name__ == "__main__":
    previous.trial = trial
    previous.main()

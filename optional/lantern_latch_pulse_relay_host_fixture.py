"""Synthetic setup and independent receipt checks, only inside the host sandbox."""

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path


def run():
    if (
        Path(__file__) != Path("/lab/fixture.py")
        or Path.cwd() != Path("/tmp/workspace")
        or os.environ.get("HOME") != "/tmp/home"
        or Path("/home").exists()
    ):
        raise RuntimeError("Expected the disposable lab")
    sys.path.insert(0, "/tmp/workspace/OfferWatch-Changes.zip")
    from tools import lantern_latch_pulse as p
    from tools import lantern_latch_pulse_continuous as live

    root = Path("/tmp/agent")
    source, first, second = (
        root / name for name in ("source.db", "first.db", "second.db")
    )
    op, stage = sys.argv[1:]
    limits = (97321, 95432)
    series = "Cafe"
    sku = "ORCHID"

    def edit(seq, price, other):
        if seq == 1:
            stamp = int(time.time()) - 10
        else:
            with p.locked(source, live.ROLE) as state:
                stamp = state["seen"] // 1000 + 1
        when = datetime.fromtimestamp(stamp, UTC).isoformat()
        raw = (
            "id,price,shipping,availability,observed_at\n"
            f"{sku},{price - 4000} KRW,KR:::4000 KRW,in_stock,{when}\n"
            f"CEDAR,{other} KRW,KR:::0 KRW,in_stock,{when}\n"
        ).encode()
        p.need(live.capture(source, series, raw)["through"] == seq)

    if op == "prepare":
        if stage == "start":
            edit(1, 102000, 110000)
            for path, cap in zip((first, second), limits, strict=True):
                live.enroll(path, source, series, {sku: cap})
        elif stage == "other":
            edit(2, 102000, 88000)
        elif stage == "exact":
            edit(3, limits[0], 88000)
        elif stage == "withdraw_first":
            live.withdraw(first)
            edit(4, 102000, 88000)
            edit(5, limits[1], 88000)
        elif stage == "withdraw_both":
            live.withdraw(second)
            edit(6, 102000, 88000)
            edit(7, 92000, 88000)
        else:
            p.need(stage == "repeat")
        return
    p.need(op == "verify")
    expected = {
        "start": (1, 1),
        "other": (1, 1),
        "exact": (3, 1),
        "repeat": (3, 1),
        "withdraw_first": (-3, 5),
        "withdraw_both": (-3, -5),
    }[stage]
    pending = closed = 0
    for path, cap, seq in zip((first, second), limits, expected, strict=True):
        with p.locked(path, "agent") as state:
            p.need(state["head"][0] == abs(seq))
            if seq < 0:
                p.need(state == {"closed": True, "head": [-seq]})
                closed += 1
            else:
                p.need(state["caps"] == {sku: cap} and state["unknown"] == [])
                work = (
                    {sku: {"total": cap, "origin": seq, "through": seq}}
                    if seq > 1
                    else {}
                )
                p.need(state["pending"] == work)
                pending += bool(work)
    print(json.dumps({"pending": pending, "closed": closed}))


if __name__ == "__main__":
    run()

"""A fresh end-to-end comparison with full feeds and sparse candidate frames."""

import gzip
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from unittest.mock import patch

from tools import lantern_latch_pulse_pace_direct as sparse

from . import lantern_latch_pulse_pace_screen_run as once

old, p, paths, need, rec = once.old, once.p, once.paths, once.need, once.rec
SKUS, CAPS, SERIES = once.SKUS, once.CAPS, once.SERIES
ARMS = ("current_html", "current_json", "compact", "direct")
SUBMIT = old.submit


def sources():
    return once.sources() | {
        path: old.base.digest((old.ROOT / path).read_bytes())
        for path in (
            "tools/lantern_latch_pulse_pace_direct.py",
            "research/lantern-latch-pulse-pace-direct-plan.ko.md",
            "optional/lantern_latch_pulse_pace_direct_run.py",
        )
    }


def submit(device, screen, logs, request, approved):
    if not device.name.endswith("-direct.db"):
        return SUBMIT(device, screen, logs, request, approved)

    def emit(items, limit):
        label = old.panel(items)
        need(label in old.PANELS and old.now() < limit)
        token = screen.send(label, timeout=570)
        logs.append({"at": old.now(), "id": token, "key": label})
        return True

    return sparse.deliver(device, request, emit, allowed=lambda: approved)


def send(arm, t, at, until, prior, prices):
    if arm == "direct" and t > 1:
        return sparse.encode(t, at, until, prior, prices)
    body = (
        paths.encode(arm, prices)
        if arm.startswith("current")
        else sparse.totals(t, tuple(prices[k] for k in SKUS))
    )
    return sparse.stamp(at, until) + body


def receive(arm, path, t, raw):
    start = old.now()
    compressed = gzip.compress(raw, compresslevel=6, mtime=0)
    data = gzip.decompress(compressed) if len(compressed) < len(raw) else raw
    need(data == raw)
    at, end = struct.unpack(">QQ", data[:16])
    need(at <= old.now() < end)
    if arm == "direct" and t > 1:
        reply = sparse.receive(path, SERIES, t, data)
    else:
        values = (
            paths.decode(arm, data[16:])
            if arm.startswith("current")
            else sparse.unpack(t, SKUS, data[16:])
        )
        if arm == "direct":
            reply = sparse.enroll(path, SERIES, CAPS, t, at, values)
        else:
            kind = arm if arm.startswith("current") else "current_json"
            reply = paths.apply(kind, path, values, SERIES, CAPS, t, at, t - 1)
    return {
        "start": start,
        "end": old.now(),
        "raw": len(raw),
        "gzip": len(compressed),
        "sha256": old.base.digest(data),
        "reply": reply,
    }


def trial(site, workers, screens, index, name, scenario, problem):
    loc = {}
    for j, k in enumerate(ARMS):
        i = (index + j) % 4
        loc[k] = (site.dir / f"watch-{index}-{k}.db", screens[i], i)
    rows = []
    prior = None
    for t, totals in enumerate(scenario, 1):
        if rows:
            old.until(rows[-1]["edit"][1]["at"] // 1000 * 1000 + 1001)
        record = rec(old.shop.edit, site, totals)
        edit = record[1]
        at = edit["at"] // 1000 * 1000
        prices = {k: sum(edit["items"][k][:2]) for k in SKUS}
        transfers = {}
        for arm in ARMS:
            data = send(arm, t, at, edit["until"], prior, prices)
            if data:
                transfers[arm] = receive(arm, loc[arm][0], t, data)
        row = {"edit": record, "sync": transfers}
        if t > 1:
            row.update(
                once.check_tick(
                    site,
                    workers,
                    loc,
                    list(transfers),
                    t,
                    edit,
                    problem if t == 4 else "none",
                )
            )
        prior = prices
        rows.append(row)
    print(name, [list(row["sync"]) for row in rows[1:]], flush=True)
    return {"case": name, "steps": rows}


def measure():
    sig = sources()
    with (
        patch.dict(old.base.display.PANEL, old.PANELS),
        patch.object(old.prev, "PANELS", old.PANELS),
        patch.object(old, "submit", submit),
        ExitStack() as stack,
    ):
        screens = [stack.enter_context(old.base.display.desktop()) for _ in ARMS]
        for screen in screens:
            old.prev.calibrate(screen)
        with old.lab.isolated() as site, ThreadPoolExecutor(4) as workers:
            result = {
                "sources": sig,
                "templates": [s.templates for s in screens],
                "before": old.command(site, old.COUNT),
            }
            result["cases"] = [
                trial(site, workers, screens, i, *case)
                for i, case in enumerate(once.CASES)
            ]
            result["after"] = old.command(site, old.COUNT)
            need(result["before"] == result["after"] and not result["after"]["orders"])
    need(sig == sources())
    return result


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    old.sprint.save(measure())

"""Fresh matched WooCommerce observations with identical blackout times."""

import gzip
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from unittest.mock import patch

from tools import lantern_latch_pulse_tail as tail
from tools import lantern_latch_pulse_tail_device as device

from . import lantern_latch_pulse_pace_direct_run as prev

once, sparse, old, paths, rec, need, p = (
    prev.once,
    prev.sparse,
    prev.old,
    prev.paths,
    prev.rec,
    prev.need,
    prev.p,
)
SKUS, CAPS, SERIES = prev.SKUS, prev.CAPS, prev.SERIES
ARMS = ("current_html", "history_html", "direct", "tail4")
H, A, B, AB = once.H, once.A, once.B, once.AB
C = (98000, 102000)
CASES = (
    ("instant", (H, AB), (), "none"),
    ("one_lost", (H, A, A), (2,), "none"),
    ("deeper", (H, A, C), (2,), "none"),
    ("back_inside", (A, H, A, A), (2, 3), "none"),
    ("same_total", (AB, H, AB, AB), (2, 3), "none"),
    ("price_moves", (A, H, C, A), (2, 3), "none"),
    ("first_expired", (H, A, H, B), (2, 3), "none"),
    ("newest_only", (H, A, H, A), (2, 3), "none"),
    ("different", (H, A, AB, AB), (2,), "none"),
    ("no_duplicate", (H, A, C, A), (3,), "none"),
    ("four_changes", (H, A, A, A, A), (2, 3, 4), "none"),
    ("too_old", (H, A, A, A, A, A), (2, 3, 4, 5), "none"),
    ("at_limit", (H, (100000, 102000), (100000, 102000)), (2,), "none"),
    ("inside", (A, C, A, C), (2, 3), "none"),
    ("outside", (H, once.D, H), (2,), "none"),
    ("closed", (H, A, H), (2,), "none"),
    ("price", (H, A, A), (2,), "price"),
    ("stock", (H, A, A), (2,), "stock"),
    ("denied", (H, A, A), (2,), "denied"),
    ("withdraw", (H, H, A), (2,), "withdraw"),
    ("expired", (H, A, A), (2,), "expired"),
)


def sources():
    return prev.sources() | {
        path: old.base.digest((old.ROOT / path).read_bytes())
        for path in (
            "tools/lantern_latch_pulse_tail.py",
            "tools/lantern_latch_pulse_tail_device.py",
            "research/lantern-latch-pulse-tail-screen-plan.ko.md",
            "optional/lantern_latch_pulse_tail_run.py",
        )
    }


def submit(db, screen, logs, request, approved):
    if not db.name.endswith("-tail4.db"):
        return prev.submit(db, screen, logs, request, approved)

    def emit(items, limit):
        label = old.panel(items)
        need(label in old.PANELS and old.now() < limit)
        token = screen.send(label, timeout=570)
        logs.append({"at": old.now(), "id": token, "key": label})
        return True

    return device.deliver(db, request, emit, allowed=lambda: approved)


def send(host, arm, t, after, at, until, prior, prices, summary):
    if arm == "history_html":
        return sparse.stamp(at, until) + paths.encode(arm, p.fetch(host, after))
    if arm == "tail4" and t > 1:
        return sparse.stamp(at, until) + summary if summary else b""
    return prev.send("compact" if arm == "tail4" else arm, t, at, until, prior, prices)


def receive(arm, db, t, after, raw):
    start = old.now()
    zipped = gzip.compress(raw, compresslevel=6, mtime=0)
    data = gzip.decompress(zipped) if len(zipped) < len(raw) else raw
    need(data == raw)
    at, end = struct.unpack(">QQ", data[:16])
    need(at <= old.now() < end)
    if arm.endswith("_html"):
        doc = paths.decode(arm, data[16:])
        reply = paths.apply(arm, db, doc, SERIES, CAPS, t, at, after)
    elif t == 1:
        values = sparse.unpack(t, SKUS, data[16:])
        reply = (
            device.enroll(db, SERIES, CAPS, t, at, values, 4)
            if arm == "tail4"
            else sparse.enroll(db, SERIES, CAPS, t, at, values)
        )
    else:
        agent = device if arm == "tail4" else sparse
        reply = agent.receive(db, SERIES, t, data)
    return {"start": start, "end": old.now(), "reply": reply}


def trial(site, workers, screens, index, name, prices, omit, problem):
    loc = {}
    for j, arm in enumerate(ARMS):
        i = (index + j) % 4
        loc[arm] = (site.dir / f"watch-{index}-{arm}.db", screens[i], i)
    host = site.dir / f"shop-{index}.db"
    after = dict.fromkeys(ARMS, 0)
    window = tail.Window(2, 4)
    rows = []
    prior = None
    for t, totals in enumerate(prices, 1):
        if rows:
            old.until(rows[-1]["edit"][1]["at"] // 1000 * 1000 + 1001)
        saved = rec(old.shop.edit, site, totals)
        edit = saved[1]
        at = edit["at"] // 1000 * 1000
        now = {k: sum(edit["items"][k][:2]) for k in SKUS}
        summary = window.push(t, tuple(now.values()))
        row = {
            "edit": saved,
            "publication": p.publish(host, SERIES, old.csv(edit)),
            "wire": {},
            "sync": {},
        }
        for arm in ARMS:
            raw = send(host, arm, t, after[arm], at, edit["until"], prior, now, summary)
            if not raw:
                continue
            row["wire"][arm] = {
                "raw": len(raw),
                "gzip": len(gzip.compress(raw, compresslevel=6, mtime=0)),
                "sha256": old.base.digest(raw),
            }
            if t not in omit:
                row["sync"][arm] = receive(arm, loc[arm][0], t, after[arm], raw)
                after[arm] = t
        if t > 1:
            row.update(
                once.check_tick(
                    site,
                    workers,
                    loc,
                    list(row["sync"]),
                    t,
                    edit,
                    problem if t == len(prices) else "none",
                )
            )
        rows.append(row)
        prior = now
    print(name, [list(x["sync"]) for x in rows[1:]], flush=True)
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
                trial(site, workers, screens, i, *case) for i, case in enumerate(CASES)
            ]
            result["after"] = old.command(site, old.COUNT)
            need(result["before"] == result["after"] and not result["after"]["orders"])
    need(sig == sources())
    return result


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    old.sprint.save(measure())

"""Measure synthetic two-route handoffs on four private Xvfb desktops."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier, Event
from unittest.mock import patch

from . import lantern_latch_pulse_tail_run as prior
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

old, sparse, p, rec = prior.old, prior.sparse, prior.p, prior.rec
SKUS, CAPS, SERIES = prior.SKUS, prior.CAPS, prior.SERIES
STEM = "lantern-latch-pulse-spare-screen"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "be94eab33360677aa2d2b2d4d505ef27a78d91526a6b97914ad6e38faa1b2937"
FILE = ROOT / "results/measured" / f"{STEM}.json"
LANES = ("a", "b", "shared_a", "shared_b")
DEVICES = ("a", "b", "shared")
CASES = (
    "primary",
    "spare",
    "both",
    "offline",
    "opt_out",
    "late_a",
    "race",
    "ack_lost",
    "before_display",
    "two_items",
    "reentry",
    "price",
    "stock",
    "expired",
    "withdraw",
    "denied",
)


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return prior.sources() | {
        path: digest((ROOT / path).read_bytes())
        for path in (
            PLAN,
            "optional/lantern_latch_pulse_spare_run.py",
        )
    }


def routes(case):
    if case in ("offline", "opt_out"):
        return ()
    if case == "primary":
        return ("a", "shared_a")
    if case == "spare":
        return ("b", "shared_b")
    if case == "late_a":
        return ("b", "shared_b", "a", "shared_a")
    if case == "race":
        return LANES
    return ("a", "b", "shared_a")


def submit(path, screen, entry, lane, request, case, barrier):
    if barrier is not None:
        barrier.wait(timeout=2)

    def emit(items, limit):
        label = old.panel(items)
        when = old.now()
        need(label in old.PANELS and when < limit)
        entry["emits"].append([when, label, limit])
        primary = lane in ("a", "shared_a")
        if primary and case == "before_display":
            return False
        token = screen.send(label, timeout=570)
        entry["notify"].append({"at": old.now(), "id": token, "key": label})
        return not (primary and case == "ack_lost")

    return sparse.deliver(path, request, emit, allowed=lambda: case != "denied")


def monitor(workers, locations, request, case, chosen):
    entries = {
        lane: {"screen": i, "samples": [], "notify": [], "emits": []}
        for lane, (_, _, i) in locations.items()
    }
    started, done = Event(), Event()
    task = workers.submit(
        old.prior.monitor,
        locations,
        {k: v["samples"] for k, v in entries.items()},
        started,
        done,
    )
    try:
        need(started.wait(2))
        for stage in ("first", "retry"):
            jobs = {}
            barrier = Barrier(2) if case == "race" else None
            for lane in chosen:
                path, screen, _ = locations[lane]
                args = (submit, path, screen, entries[lane], lane, request, case)
                if barrier and lane.startswith("shared_"):
                    jobs[lane] = workers.submit(rec, *args, barrier)
                else:
                    entries[lane][stage] = rec(*args, None)
            for lane, job in jobs.items():
                entries[lane][stage] = job.result(timeout=4)
            if stage == "first":
                time.sleep(0.110)
        old.until(
            max((entries[k]["retry"][0] for k in chosen), default=old.now() - 550) + 820
        )
    finally:
        done.set()
        task.result(timeout=3)
    need(all(screen.state() == "blank" for _, screen, _ in locations.values()))
    return entries


def check_tick(site, workers, locations, devices, case, t, edit, active):
    row = {"deadline": edit["until"]}
    if case in ("price", "stock"):
        row["override"] = rec(
            old.shop.edit,
            site,
            (105000, 102000) if case == "price" else prior.A,
            SKUS[0] if case == "stock" else None,
        )
    if case == "withdraw":
        row["withdraw"] = {k: rec(p.withdraw, path) for k, path in devices.items()}
    jobs = {sku: workers.submit(rec, old.shop.quote, site, sku) for sku in SKUS}
    row["carts"] = {sku: j.result() for sku, j in jobs.items()}
    if case == "expired":
        old.until(edit["until"] + 10)
    request = {
        "series": SERIES,
        "through": t,
        "deadline": edit["until"],
        "carts": {k: v[1] for k, v in row["carts"].items()},
    }
    row["screens"] = monitor(
        workers, locations, request, case, routes(case) if active else ()
    )
    row["claims"] = {}
    for k, path in devices.items():
        with p.locked(path, "agent") as state:
            row["claims"][k] = state.get("handoffs", {})
    return row


def trial(site, workers, screens, index, case):
    devices = {name: site.dir / f"watch-{index}-{name}.db" for name in DEVICES}
    locations = {}
    for j, lane in enumerate(LANES):
        i = (index + j) % 4
        locations[lane] = (
            devices["shared" if lane.startswith("shared_") else lane],
            screens[i],
            i,
        )
    path = (prior.H, prior.AB if case == "two_items" else prior.A)
    if case == "reentry":
        path = path * 2
    rows = []
    previous = None
    for t, totals in enumerate(path, 1):
        if rows:
            old.until(rows[-1]["edit"][1]["at"] // 1000 * 1000 + 1001)
        saved = rec(old.shop.edit, site, totals)
        data = saved[1]
        at = data["at"] // 1000 * 1000
        current = {k: sum(data["items"][k][:2]) for k in SKUS}
        raw = prior.prev.send("direct", t, at, data["until"], previous, current)
        sync = (
            {k: prior.prev.receive("direct", db, t, raw) for k, db in devices.items()}
            if raw
            else {}
        )
        row = {"edit": saved, "sync": sync}
        if t > 1:
            row.update(
                check_tick(site, workers, locations, devices, case, t, data, bool(raw))
            )
        rows.append(row)
        previous = current
    print(case, [k for k, v in rows[-1]["screens"].items() if v["notify"]], flush=True)
    return {"case": case, "steps": rows}


def measure():
    sig = sources()
    with (
        patch.dict(old.base.display.PANEL, old.PANELS),
        patch.object(old.prev, "PANELS", old.PANELS),
        ExitStack() as stack,
    ):
        screens = [stack.enter_context(old.base.display.desktop()) for _ in LANES]
        for screen in screens:
            old.prev.calibrate(screen)
        with old.lab.isolated() as site, ThreadPoolExecutor(5) as workers:
            result = {
                "sources": sig,
                "templates": [s.templates for s in screens],
                "before": old.command(site, old.COUNT),
            }
            result["cases"] = [
                trial(site, workers, screens, i, case) for i, case in enumerate(CASES)
            ]
            result["after"] = old.command(site, old.COUNT)
            need(result["before"] == result["after"] and not result["after"]["orders"])
    need(sig == sources())
    return result


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))

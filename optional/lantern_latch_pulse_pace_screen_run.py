"""One post-registration HTML read, timed by a clock or by a merchant hint."""

import gzip
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse_pace as pace

from . import lantern_latch_pulse_screen_run as old

p, paths, need, rec = old.p, old.paths, old.need, old.recorded
SKUS, CAPS, SERIES = old.SKUS, old.CAPS, old.SERIES
ARMS = ("current_html", "history_html", "bell", "range")
H = (102000, 102000)
A = (99000, 102000)
B = (102000, 98000)
AB = (99000, 98000)
D = (101000, 102000)
CASES = (
    ("short", (H, A, H, H), "none"),
    ("decoy", (H, D, A, H), "none"),
    ("two", (H, D, AB, H), "none"),
    ("other", (H, (102000, 101000), B, H), "none"),
    ("at_limit", (H, D, (100000, 102000), H), "none"),
    ("return", (A, H, H, A), "none"),
    ("last", (H, H, H, AB), "none"),
    ("decoy_last", (H, D, D, A), "none"),
    ("too_early", (H, A, H, AB), "none"),
    ("different", (H, A, H, B), "none"),
    ("inside", (A, (98000, 102000), A, A), "none"),
    ("outside", (H, D, H, D), "none"),
    ("rise_before_cart", (H, H, H, A), "price"),
    ("out_of_stock", (H, H, H, A), "stock"),
    ("denied", (H, H, H, A), "denied"),
    ("withdrawn", (H, H, H, A), "withdraw"),
    ("expired", (H, H, H, A), "expired"),
)


def sources():
    return old.sources() | {
        path: old.base.digest((old.ROOT / path).read_bytes())
        for path in (
            "tools/lantern_latch_pulse_pace.py",
            "tools/lantern_latch_pulse_pace_hint.py",
            "research/lantern-latch-pulse-pace-screen-plan.ko.md",
            "optional/lantern_latch_pulse_pace_screen_run.py",
        )
    }


def receive(shop, device, arm, t, at):
    start = old.now()
    kind = arm if arm.endswith("_html") else "history_html"
    after = int(t > 1)
    doc = p.fetch(shop, after if kind == "history_html" else 0)
    if kind == "current_html":
        doc = doc["prices"]
    raw = paths.encode(kind, doc)
    zipped = gzip.compress(raw, compresslevel=6, mtime=0)
    body = gzip.decompress(zipped)
    decoded = paths.decode(kind, body)
    need(decoded == doc)
    reply = paths.apply(kind, device, decoded, SERIES, CAPS, t, at, after)
    return {
        "start": start,
        "end": old.now(),
        "raw": len(raw),
        "gzip": len(zipped),
        "sha256": old.base.digest(body),
        "reply": reply,
    }


def monitor(workers, locations, chosen, request, fault):
    records = {
        arm: {"screen": index, "notify": [], "samples": []}
        for arm, (_, _, index) in locations.items()
    }
    started, done = Event(), Event()
    task = workers.submit(
        old.prior.monitor,
        locations,
        {k: v["samples"] for k, v in records.items()},
        started,
        done,
    )
    try:
        need(started.wait(2))
        for stage in ("first", "retry"):
            for arm in chosen:
                entry = records[arm]
                device, screen, _ = locations[arm]
                entry[stage] = rec(
                    old.submit,
                    device,
                    screen,
                    entry["notify"],
                    request,
                    fault != "denied",
                )
            if stage == "first":
                time.sleep(0.110)
        old.until(
            max((records[k]["retry"][0] for k in chosen), default=old.now() - 680) + 820
        )
    finally:
        done.set()
        task.result(timeout=3)
    need(all(screen.state() == "blank" for _, screen, _ in locations.values()))
    return records


def check_tick(site, workers, locations, chosen, t, edit, fault):
    row = {}
    if fault in ("price", "stock"):
        row["override"] = rec(
            old.shop.edit,
            site,
            (105000, 102000) if fault == "price" else A,
            SKUS[0] if fault == "stock" else None,
        )
    if fault == "withdraw":
        row["withdraw"] = {k: rec(p.withdraw, loc[0]) for k, loc in locations.items()}
    jobs = {k: workers.submit(rec, old.shop.quote, site, k) for k in SKUS}
    carts = row["carts"] = {k: j.result() for k, j in jobs.items()}
    deadline = row["deadline"] = edit["until"]
    if fault == "expired":
        old.until(deadline + 10)
    request = {
        "series": SERIES,
        "through": t,
        "deadline": deadline,
        "carts": {k: v[1] for k, v in carts.items()},
    }
    row["screens"] = monitor(workers, locations, chosen, request, fault)
    return row


def run_case(site, workers, screens, i, name, scenario, fault):
    host = site.dir / f"merchant-{i}.db"
    locations = {}
    for j, arm in enumerate(ARMS):
        idx = (i + j) % 4
        locations[arm] = (site.dir / f"private-{i}-{arm}.db", screens[idx], idx)
    rows = []
    prior = first = None
    reads = {k: [] for k in ARMS}
    for t, prices in enumerate(scenario, 1):
        if rows:
            old.until(rows[-1]["edit"][1]["at"] // 1000 * 1000 + 1001)
        record = rec(old.shop.edit, site, prices)
        edit = record[1]
        full = p.publish(host, SERIES, old.csv(edit))
        current = tuple(sum(edit["items"][k][:2]) for k in SKUS)
        at = edit["at"] // 1000 * 1000
        row = {"edit": record, "publication": full}
        if t == 1:
            first = current
            chosen = ARMS
            routers = {
                k: pace.Router(
                    [first],
                    [tuple(CAPS[key] for key in SKUS)],
                    k if k in ("bell", "range") else "bell",
                    3,
                    1,
                    "clock" if k.endswith("_html") else "first",
                    1,
                    (3,) if k.endswith("_html") else (),
                )
                for k in ARMS
            }
        else:
            packets = {
                k: pace.hint.encode(k, t, first, prior, current)
                for k in ("bell", "range")
            }
            row["hints"] = {k: raw.hex() for k, raw in packets.items()}
            chosen = []
            for arm, router in routers.items():
                if router.receive(t, [packets.get(arm, b"")]):
                    reads[arm].append(t)
                    chosen.append(arm)
        row["sync"] = {
            arm: receive(host, locations[arm][0], arm, t, at) for arm in chosen
        }
        if t > 1:
            row.update(
                check_tick(
                    site,
                    workers,
                    locations,
                    chosen,
                    t,
                    edit,
                    fault if t == 4 else "none",
                )
            )
        rows.append(row)
        prior = current
    need(all(len(v) == 1 for v in reads.values()))
    print(name, reads, flush=True)
    return {"case": name, "steps": rows}


def measure():
    sig = sources()
    with (
        patch.dict(old.base.display.PANEL, old.PANELS),
        patch.object(old.prev, "PANELS", old.PANELS),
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
                run_case(site, workers, screens, i, *case)
                for i, case in enumerate(CASES)
            ]
            result["after"] = old.command(site, old.COUNT)
            need(result["before"] == result["after"] and not result["after"]["orders"])
    need(sig == sources())
    return result


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    old.sprint.save(measure())

"""One isolated WooCommerce catalog, four policies and individual guest receipts."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_time as api

from . import lantern_latch_pulse_screen_run as old
from . import lantern_latch_pulse_time_shop as shop
from .lantern_latch_pulse_screen_run import (
    CAPS,
    COUNT,
    PANELS,
    ROOT,
    SERIES,
    SKUS,
    base,
    command,
    lab,
    need,
    now,
    panel,
    paths,
    prev,
    prior,
    recorded,
    sprint,
    until,
)

ARMS = ("current", "shared", "after", "before")
H = [102000, 102000]
L = [99000, 98000]
A = [99000, 102000]
B = [102000, 98000]
BOTH = (18, 18)
SHORT = (2, 18)
SWAP = (18, 2)
CASES = (
    ("pair", (H, L), BOTH, "none"),
    ("first_ends", (H, L), SHORT, "none"),
    ("second_ends", (H, L), SWAP, "none"),
    ("both_end", (H, L), (2, 2), "none"),
    ("only_expired", (H, A), SHORT, "none"),
    ("only_live", (H, B), SHORT, "none"),
    ("return", (L, H, L), BOTH, "none"),
    ("return_first", (L, H, L), SWAP, "none"),
    ("return_second", (L, H, L), SHORT, "none"),
    ("split", (A, H, L), SHORT, "none"),
    ("unchanged", (L, L), BOTH, "none"),
    ("closed", (H, L, H), BOTH, "none"),
    ("unpublished_extension", (H, L), SHORT, "extend"),
    ("unpublished_cut", (H, L), BOTH, "shorten"),
    ("price", (H, L), BOTH, "price"),
    ("stock", (H, L), BOTH, "stock"),
    ("withdraw", (H, L), BOTH, "withdraw"),
    ("denied", (H, L), BOTH, "denied"),
)


def sources():
    return old.sources() | {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "tools/lantern_latch_pulse_time.py",
            "optional/lantern_latch_pulse_time_run.py",
            "optional/lantern_latch_pulse_time_shop.py",
            "optional/lantern_latch_pulse_time_shop.php",
            "research/lantern-latch-pulse-time-plan.ko.md",
        )
    }


def csv(edit):
    def stamp(ms):
        return datetime.fromtimestamp(ms // 1000, UTC).isoformat()

    records = [
        "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at"
    ]
    at = stamp(edit["at"])
    for sku in SKUS:
        end = stamp(edit["until"][sku])
        unit, fee, stock = edit["items"][sku]
        need(stock is True)
        records.append(
            f"{sku},120000 KRW,{unit} KRW,{at}/{end},KR:::{fee} KRW,in_stock,{at}"
        )
    return ("\n".join(records) + "\n").encode()


def submit(site, pool, device, screen, entry, arm, doc, stamp, approved):
    logs = entry["notify"]

    def emit(items, limit):
        key = panel(items)
        need(key in PANELS and now() < limit)
        ident = screen.send(key, timeout=570)
        logs.append({"at": now(), "id": ident, "key": key})
        return True

    def carts(keys):
        need(not entry["carts"])
        tasks = {k: pool.submit(recorded, shop.quote, site, k) for k in keys}
        entry["carts"] = {k: t.result() for k, t in tasks.items()}
        return {k: r[1] for k, r in entry["carts"].items()}

    def shared(ends, at):
        earliest = min(ends.values())
        return dict.fromkeys(ends, earliest) if earliest > at + api.gate.MARGIN else {}

    if arm in ("current", "before"):
        return api.visit(
            device, doc, stamp=stamp, allowed=lambda: approved, carts=carts, emit=emit
        )
    select = shared if arm == "shared" else lambda ends, at: ends
    return api._run(device, doc, stamp, lambda: approved, carts, emit, 1, 2, select)


def exchange(shop_db, devices, n, at, after):
    docs = paths.make(shop_db, after)
    results = {}
    for arm, path in devices.items():
        kind = "current_html" if arm == "current" else "hybrid"
        body = paths.encode(kind, docs[kind])
        doc = paths.decode(kind, body)
        results[arm] = paths.apply(kind, path, doc, SERIES, CAPS, n, at, after)
    return results


def exercise(site, screens):
    rows = []
    with ThreadPoolExecutor(4) as pool:
        for i, (name, seqs, seconds, fault) in enumerate(CASES):
            shop_db = site.dir / f"timed-{i}.sqlite"
            devices = {arm: site.dir / f"d-{i}-{arm}.sqlite" for arm in ARMS}
            row = {"case": name, "steps": []}
            at = 0
            for n, totals in enumerate(seqs, 1):
                if n > 1:
                    until(at + 1001)
                edit = recorded(
                    shop.edit, site, totals, seconds if n == len(seqs) else BOTH
                )
                at = edit[1]["at"] // 1000 * 1000
                raw = csv(edit[1])
                full = p.publish(shop_db, SERIES, raw)
                row["steps"].append({"edit": edit, "full": full})
                if n == 1 or n == len(seqs):
                    row["init" if n == 1 else "sync"] = exchange(
                        shop_db, devices, n, at, 0 if n == 1 else 1
                    )
            doc = row["notice"] = api.notice(shop_db, raw)
            stamp = row["stamp"] = p.digest(doc)
            edits = [edit[1]]
            if fault in ("extend", "shorten", "price", "stock"):
                row["override"] = recorded(
                    shop.edit,
                    site,
                    [105000 if fault == "price" else totals[0], totals[1]],
                    SHORT if fault == "shorten" else BOTH,
                    SKUS[0] if fault == "stock" else None,
                )
                edits.append(row["override"][1])
            if fault == "withdraw":
                row["withdraw"] = {
                    arm: recorded(p.withdraw, path) for arm, path in devices.items()
                }
            for e in edits:
                if e["base"] + 2000 in e["until"].values():
                    until(e["base"] + 2035)
            row["ready"] = now()
            arms = row["arms"] = {
                arm: {"screen": (i + j) % 4, "notify": [], "samples": [], "carts": {}}
                for j, arm in enumerate(ARMS)
            }
            locations = {
                arm: (devices[arm], screens[r["screen"]], r["screen"])
                for arm, r in arms.items()
            }
            samples = {k: r["samples"] for k, r in arms.items()}
            started, done = Event(), Event()
            task = pool.submit(prior.monitor, locations, samples, started, done)
            shift = i % 4
            try:
                need(started.wait(2))
                for stage in ("first", "retry"):
                    for arm in ARMS[shift:] + ARMS[:shift]:
                        entry = arms[arm]
                        path, screen, _ = locations[arm]
                        entry[stage] = recorded(
                            submit,
                            site,
                            pool,
                            path,
                            screen,
                            entry,
                            arm,
                            doc,
                            stamp,
                            fault != "denied",
                        )
                    if stage == "first":
                        time.sleep(0.110)
                until(max(x["retry"][0] for x in arms.values()) + 810)
            finally:
                done.set()
                task.result(timeout=3)
            need(all(s.state() == "blank" for s in screens))
            print(
                name,
                [(r["first"][1]["status"], len(r["carts"])) for r in arms.values()],
                flush=True,
            )
            rows.append(row)
    return rows


def measure():
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
    ):
        screens = [stack.enter_context(base.display.desktop()) for _ in ARMS]
        for screen in screens:
            prev.calibrate(screen)
        with lab.isolated() as site:
            data = {
                "sources": sig,
                "templates": [s.templates for s in screens],
                "before": command(site, COUNT),
            }
            data["rows"] = exercise(site, screens)
            data["after"] = command(site, COUNT)
            need(data["before"] == data["after"] and sig == sources())
    return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())

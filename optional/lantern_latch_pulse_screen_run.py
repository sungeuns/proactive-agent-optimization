"""Fresh scheduled WooCommerce sales, a disconnected watcher and four private screens."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_gate as gate

from . import lantern_latch_pulse_paths as paths
from . import lantern_latch_pulse_shop as shop
from . import lantern_latch_receipt_run as prior
from .lantern_latch_receipt_run import (
    COUNT,
    ROOT,
    base,
    command,
    lab,
    need,
    now,
    prev,
    recorded,
    sprint,
    until,
)

ARMS = paths.ARMS
SKUS = ("SKU0000", "SKU0001")
CAPS = dict.fromkeys(SKUS, 100000)
SERIES = "Coast"
CASES = (
    ("single", ([102000, 102000], [99000, 102000]), "none"),
    ("pair", ([102000, 102000], [99000, 98000]), "none"),
    ("later", ([102000, 102000], [98000, 102000], [99000, 102000]), "none"),
    ("return", ([99000, 102000], [100001, 102000], [99000, 102000]), "none"),
    (
        "split",
        ([99000, 102000], [100001, 102000], [98000, 99000], [99000, 98000]),
        "none",
    ),
    ("reverse", ([102000, 98000], [102000, 102000], [102000, 98000]), "none"),
    ("both_return", ([99000, 98000], [102000, 102000], [99000, 98000]), "none"),
    ("closed", ([102000, 102000], [99000, 98000], [102000, 102000]), "none"),
    ("same", ([99000, 98000], [98000, 99000], [99000, 98000]), "none"),
    ("only_second", ([102000, 102000], [99000, 102000], [102000, 98000]), "none"),
    ("at_cap", ([102000, 102000], [100000, 102000]), "none"),
    ("stock", ([102000, 102000], [99000, 102000]), "stock"),
    ("price", ([102000, 102000], [99000, 102000]), "price"),
    ("mixed", ([102000, 102000], [99000, 98000]), "mixed"),
    ("withdraw", ([102000, 102000], [99000, 98000]), "withdraw"),
    ("denied", ([102000, 102000], [99000, 98000]), "denied"),
    ("expired", ([102000, 102000], [99000, 98000]), "expired"),
)


def panel(items):
    return ",".join(f"{sku}={value}" for sku, value in items)


def panels():
    a, b = SKUS
    options = [[(a, n)] for n in (98000, 99000, 100000)] + [
        [(b, n)] for n in (98000, 99000)
    ]
    options.append([(a, 99000), (b, 98000)])
    return {
        panel(items): (
            "OfferWatch  /  배송비 포함",
            "   ·   ".join(f"{k}  {v:,}원" for k, v in items),
        )
        for items in options
    }


PANELS = panels()


def sources():
    return prior.sources() | {
        path: base.digest((ROOT / path).read_bytes())
        for path in (
            "research/lantern-latch-pulse-screen-plan.ko.md",
            "tools/lantern_latch_pulse.py",
            "tools/lantern_latch_pulse_csv.py",
            "tools/lantern_latch_pulse_wire.py",
            "tools/lantern_latch_pulse_gate.py",
            "tools/lantern_latch_pulse_hybrid.py",
            "optional/lantern_latch_pulse_screen_run.py",
            "optional/lantern_latch_pulse_paths.py",
            "optional/lantern_latch_pulse_http.py",
            "optional/lantern_latch_pulse_shop.py",
            "optional/lantern_latch_pulse_shop.php",
            "optional/native_display.py",
        )
    }


def csv(edit):
    def stamp(ms):
        return datetime.fromtimestamp(ms // 1000, UTC).isoformat()

    records = [
        "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at"
    ]
    at = stamp(edit["at"])
    end = stamp(edit["until"])
    for sku in SKUS:
        unit, fee, stock = edit["items"][sku]
        need(stock is True)
        records.append(
            f"{sku},120000 KRW,{unit} KRW,{at}/{end},KR:::{fee} KRW,in_stock,{at}"
        )
    return ("\n".join(records) + "\n").encode()


def submit(device, screen, logs, request, approved):
    def emit(items, limit):
        key = panel(items)
        need(key in PANELS and now() < limit)
        ident = screen.send(key, timeout=570)
        logs.append({"at": now(), "id": ident, "key": key})
        return True

    return gate.deliver(device, request, emit, allowed=lambda: approved)


def exercise(site, server, screens):
    rows = []
    with ThreadPoolExecutor(4) as pool:
        for i, (name, seqs, fault) in enumerate(CASES):
            shop_db = site.dir / f"seller-{i}.sqlite"
            devices = {arm: site.dir / f"device-{i}-{arm}.sqlite" for arm in ARMS}
            row = {"case": name, "steps": []}
            at = 0
            for n, totals in enumerate(seqs, 1):
                if n > 1:
                    until(at + 1001)
                edit = recorded(shop.edit, site, totals)
                at = edit[1]["at"] // 1000 * 1000
                full = p.publish(shop_db, SERIES, csv(edit[1]))
                row["steps"].append({"edit": edit, "full": full})
                if n == 1 or n == len(seqs):
                    after = 0 if n == 1 else 1
                    row["init" if n == 1 else "sync"] = paths.receive(
                        server,
                        paths.make(shop_db, after),
                        devices,
                        SERIES,
                        CAPS,
                        n,
                        at,
                        after,
                    )
            deadline = row["deadline"] = edit[1]["until"]
            if fault in ("stock", "mixed", "price"):
                row["override"] = recorded(
                    shop.edit,
                    site,
                    [105000 if fault == "price" else totals[0], totals[1]],
                    None if fault == "price" else SKUS[0],
                )
            if fault == "withdraw":
                row["withdraw"] = {
                    arm: recorded(p.withdraw, path) for arm, path in devices.items()
                }
            jobs = {sku: pool.submit(recorded, shop.quote, site, sku) for sku in SKUS}
            row["carts"] = {sku: job.result() for sku, job in jobs.items()}
            req = {
                "series": SERIES,
                "through": n,
                "deadline": deadline,
                "carts": {k: v[1] for k, v in row["carts"].items()},
            }
            if fault == "expired":
                until(deadline + 10)
            arms = row["arms"] = {
                arm: {"screen": (i + j) % 4, "notify": [], "samples": []}
                for j, arm in enumerate(ARMS)
            }
            locations = {
                arm: (devices[arm], screens[r["screen"]], r["screen"])
                for arm, r in arms.items()
            }
            samples = {k: r["samples"] for k, r in arms.items()}
            started, done = Event(), Event()
            task = pool.submit(prior.monitor, locations, samples, started, done)
            try:
                need(started.wait(2))
                for stage in ("first", "retry"):
                    for arm in ARMS:
                        entry = arms[arm]
                        path, screen, _ = locations[arm]
                        entry[stage] = recorded(
                            submit,
                            path,
                            screen,
                            entry["notify"],
                            req,
                            fault != "denied",
                        )
                    if stage == "first":
                        time.sleep(0.110)
                until(max(x["retry"][0] for x in arms.values()) + 810)
            finally:
                done.set()
                task.result(timeout=3)
            need(all(s.state() == "blank" for s in screens))
            print(name, [r["first"][1]["status"] for r in arms.values()], flush=True)
            rows.append(row)
    return rows


def measure():
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
        paths.relay() as server,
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
            data["rows"] = exercise(site, server, screens)
            data["after"] = command(site, COUNT)
            need(data["before"] == data["after"] and sig == sources())
    return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())

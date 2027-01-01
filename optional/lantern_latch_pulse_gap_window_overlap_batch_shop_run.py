"""Measure opportunity latency of early streaming vs one batch on isolated screens."""

import sqlite3
import subprocess
import sys
from contextlib import ExitStack
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from . import lantern_latch_pulse_gap_window_overlap_batch_run as bench
from . import lantern_latch_pulse_gap_window_overlap_shop_run as shop
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, rec = shop.base, shop.old, shop.rec
SKU = shop.SKU
SIZE = 500
ARMS = ("open", "batch")
CASES = (
    ("first", 1),
    ("middle", 250),
    ("last", 500),
    ("last_again", 500),
    ("middle_again", 250),
    ("first_again", 1),
    ("quiet", 500),
    ("withdrawn", 1),
)
PLAN = ROOT / "research" / (bench.STEM + "-shop-plan.ko.md")
PLAN_SHA = "b1fc97c9d26f2d47f804a7554f9923dd149ead2639901855c7722000b11fb763"
FILE = bench.FILE.with_name(bench.STEM + "-shop.json")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "shop": digest(canonical(shop.sources())),
        "benchmark": digest(canonical(bench.sources())),
        "runner": digest(Path(__file__).read_bytes()),
        "plan": PLAN_SHA,
    }


def sku(i):
    return f"SKU{i:04d}"


def emit(tables):
    items = [[sku(i), [b.get(sku(i), 99000) for _, b in tables]] for i in range(SIZE)]
    return subprocess.check_output(
        [
            "node",
            "-e",
            "process.stdout.write(require(process.argv[1]).publish(...JSON.parse(require('node:fs').readFileSync(0,'utf8'))))",
            str(bench.kit.PUBLISHER),
        ],
        input=canonical(["Coast", [t for t, _ in tables], items]),
        timeout=10,
    ).decode()


def confirm(record, site, screen, ticket, view):
    record["review"] = [old.now(), ticket]
    cart = record["cart"] = rec(base.call, site, "quote", SKU)
    now = record["check"] = old.now()
    status = shop.gate.check(
        ticket,
        cart[1],
        sku=SKU,
        cap=100000,
        observed=view["observed"],
        sale=view["sale"],
        firm=view["start"] + 5000,
        now=now,
        consent=view["consent"],
    )
    record["status"] = status
    if status == "ready":
        key = old.panel(((SKU, ticket["total"]),))
        need(key in old.PANELS)
        record["key"] = key
        record["send"] = rec(screen.send, key, timeout=3500)


def action(reader, site, screen, view, go, ready):
    ready.set()
    need(go.wait(4))
    start = old.now()
    at = view["observed"]
    now = start // 1000
    raw = view["body"].encode()
    log = {"start": start}
    if reader.arm == "open":
        advanced = {}
        # Only this baseline calls one.observation. Batch uses its own Snapshot.
        with patch.object(bench.one, "observation", bench.cached(raw, at, now)):
            for tag, db in reader.opened.items():
                row = advanced[tag] = bench.persistent(db, "sync", now, at, raw)
                if row["pending"]:
                    need(tag == "target")
                    ticket = bench.persistent(db, "take", old.now() // 1000, at, None)
                    confirm(log, site, screen, ticket, view)
    else:
        advanced = reader.call("sync", now, at, raw)
        keys = [key for key, value in advanced.items() if value["pending"]]
        if keys:
            need(keys == ["target"])
            ticket = reader.call("take", old.now() // 1000, at, keys=keys)["target"]
            confirm(log, site, screen, ticket, view)
    log["end"] = old.now()
    log["responses"] = digest(canonical(advanced))
    return log


def initialize(folder, position, row, tables, stack):
    ids = list(range(1, SIZE))
    ids.insert(position - 1, 0)
    at = tables[-1][0]
    users = {
        ("target" if i == 0 else f"watch{i}"): {
            "series": "Coast",
            "sku": sku(i),
            "stop": at + 240,
            "cap": 100000,
        }
        for i in ids
    }
    row["opening"] = rec(emit, tables)
    data = row["opening"][1].encode()
    readers = {}
    row["init"] = records = {}
    for arm in row["order"]:
        directory = folder / arm
        directory.mkdir()
        r = readers[arm] = bench.Runner(arm, users, directory)
        begin = old.now()
        records[arm] = [
            begin,
            digest(canonical(r.call("init", begin // 1000, at, data))),
            old.now(),
        ]
        if arm == "open":
            for key, path in r.paths.items():
                db = sqlite3.connect(
                    path.as_uri() + "?mode=rw",
                    uri=True,
                    timeout=5,
                    check_same_thread=False,
                )
                stack.callback(db.close)
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA secure_delete=ON")
                r.opened[key] = db
    return readers


def trial(folder, site, workers, screens, index, name, position):
    order = ARMS if index % 2 == 0 else ARMS[::-1]
    row = {
        "case": name,
        "position": position,
        "order": order,
        "steps": [],
        "screens": {},
    }
    directory = folder / str(index)
    directory.mkdir()
    devices = {}
    for k, arm in enumerate(order):
        devices[arm] = (None, screens[k], k)
        row["screens"][arm] = {"screen": k, "samples": []}
    started, done = Event(), Event()
    task = workers.submit(
        old.prior.monitor,
        devices,
        {k: v["samples"] for k, v in row["screens"].items()},
        started,
        done,
    )
    try:
        need(started.wait(2))
        tables = []
        php = site.dir / "load.php"
        if not index:
            php.write_bytes(shop.php())
        with patch.object(base, "PHP", php), ExitStack() as stack:
            for i, amount in enumerate(
                (99000, 99000, 99000 if name == "quiet" else 101000, 99000)
            ):
                old.until((old.now() // 1000 + 1) * 1000 + 10)
                change = rec(
                    base.call, site, "edit", "new", amount, 99000, *base.NORMAL
                )
                carts = base.quotes(site, workers)
                row["steps"].append({"edit": change, "carts": carts})
                board = shop.lab.prior.lab.source.live.checked(change[1], carts)[1]
                tables.append((change[1]["at"] // 1000, board))
                if i == 1:
                    readers = initialize(directory, position, row, tables, stack)
                need(old.now() < change[1]["until"])
            go = Event()
            view = row["view"] = {
                "observed": tables[-1][0],
                "sale": change[1]["until"],
                "consent": name != "withdrawn",
            }
            ready = {k: Event() for k in order}
            jobs = {
                k: workers.submit(
                    action, readers[k], site, devices[k][1], view, go, ready[k]
                )
                for k in order
            }
            need(all(v.wait(2) for v in ready.values()))
            view["begin"] = old.now()
            view["body"] = emit(tables)
            view["start"] = old.now()
            go.set()
            row["results"] = {k: j.result(timeout=30) for k, j in jobs.items()}
            old.until(max(view["start"] + 5010, old.now() + 850))
            row["rise"] = rec(base.call, site, "edit", "new", *shop.HIGH, *base.NORMAL)
            row["rise_carts"] = base.quotes(site, workers)
    finally:
        done.set()
        task.result(timeout=3)
    exact(row["results"]["open"]["responses"], row["results"]["batch"]["responses"])
    print(
        name,
        [
            (k, v.get("status", "quiet"), v.get("check", v["end"]) - view["start"])
            for k, v in row["results"].items()
        ],
        flush=True,
    )
    return row


def measure():
    runtime = old.lab.shop.rt
    bootstrap = runtime.store

    def uncached(*args, **kwargs):
        return bootstrap(*args, **(kwargs | {"bytecode": False}))

    with (
        TemporaryDirectory(dir=ROOT / "artifacts") as tmp,
        patch.object(runtime, "store", uncached),
        patch.multiple(
            base,
            ARMS=ARMS,
            CASES=CASES,
            sources=sources,
            run_case=partial(trial, Path(tmp)),
        ),
    ):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as output:
        output.write(raw)
    print(len(raw), digest(raw))

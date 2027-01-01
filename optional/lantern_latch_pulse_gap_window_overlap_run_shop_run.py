"""Paired WooCommerce prices and six private virtual displays. Explicit opt-in only."""

import sys
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_overlap_run as client

from . import lantern_latch_pulse_gap_window_overlap_shop_run as shop
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, rec = shop.base, shop.old, shop.rec
STEM = shop.kit.STEM + "-run-shop"
FILE = ROOT / "results/measured" / (STEM + ".json")
PLAN = ROOT / "research" / (STEM + "-plan.ko.md")
PLAN_SHA = "9343d9a33c8979e9d9031ef2d762b99f8e6e12a9ae0f94719f7785b47db3a916"
MODES = ("html", "json", "run")
ARMS = {
    mode + "_" + name: (mode, wait)
    for name, wait in (("opening", False), ("waiting", True))
    for mode in MODES
}
CASES = (
    ("direct", None, 120000, 120000),
    ("hidden", None, 99000, 101000),
    ("waiting", 1, 120000, 120000),
    ("both", 1, 99000, 101000),
    ("missing", 4, 120000, 120000),
    ("edge", None, 99000, 100000),
    ("first_low", 1, 99000, 99000),
    ("shipping", None, 120000, 120000),
    ("withdrawn", None, 120000, 120000),
    ("late", None, 120000, 120000),
)


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "source": digest(canonical(shop.sources())),
        "client": digest(Path(client.__file__).read_bytes()),
        "runner": digest(Path(__file__).read_bytes()),
    }


def publish(tables):
    return {
        mode: client.publish(mode, shop.SERIES, tables).decode("utf-8")
        for mode in MODES
    }


def local(path, body, at, user):
    raw = body.encode("utf-8")
    primary = client.handle(path, "init" if user else "sync", at, at, raw, user)
    repeated = client.handle(path, "sync", at, at, raw)
    need(repeated["status"] != "review")
    return {
        "first": primary,
        "repeat": repeated,
        "ticket": primary if primary["status"] == "review" else None,
    }


def visit(folder, tables, order, configs):
    at = tables[-1][0]
    public = rec(publish, tables)
    readers = {}
    for arm in order:
        body = public[1][ARMS[arm][0]]
        readers[arm] = rec(local, folder / (arm + ".db"), body, at, configs.get(arm))
    return {"public": public, "readers": readers}


def trial(root, site, workers, screens, index, name, omit, second, third):
    folder = root / str(index)
    folder.mkdir(mode=0o700)
    main, fee = site.dir / "trial.php", site.dir / "fees.php"
    if not index:
        main.write_bytes(shop.php())
        fee.write_bytes(shop.php(True))
    arms = list(ARMS)
    offset = index % len(arms)
    order = arms[offset:] + arms[:offset]
    row = {"case": name, "order": order, "screens": {}, "steps": []}
    devices = {}
    for arm in order:
        k = (index + arms.index(arm)) % len(arms)
        devices[arm] = (None, screens[k], k)
        row["screens"][arm] = {"screen": k, "samples": []}
    started, done = Event(), Event()
    task = workers.submit(
        old.prior.monitor,
        devices,
        {arm: entry["samples"] for arm, entry in row["screens"].items()},
        started,
        done,
    )
    try:
        need(started.wait(2))
        tables = []
        with patch.object(base, "PHP", main):
            for i, value in enumerate((99000, 99000, second, third, 99000)):
                old.until((old.now() // 1000 + 1) * 1000 + 10)
                change = rec(base.call, site, "edit", "new", value, 99000, *base.NORMAL)
                carts = base.quotes(site, workers)
                step = {"edit": change, "carts": carts}
                row["steps"].append(step)
                edit = change[1]
                board = shop.lab.prior.lab.source.live.checked(edit, carts)[1].copy()
                if i == omit:
                    del board[shop.SKU]
                at = edit["at"] // 1000
                tables.append((at, board))
                if i == 1:
                    row["users"] = {
                        arm: {
                            "sku": shop.SKU,
                            "series": shop.SERIES,
                            "cap": shop.CAP,
                            "stop": at + 120,
                            "mode": mode,
                            "wait": wait,
                        }
                        for arm, (mode, wait) in ARMS.items()
                    }
                if i in (1, 2, 4):
                    step["visit"] = visit(
                        folder, tables, order, row["users"] if i == 1 else {}
                    )
                    if i < 4:
                        need(
                            all(
                                not v[1]["ticket"]
                                for v in step["visit"]["readers"].values()
                            )
                        )
                if i == 4:
                    shop.decide(name, step["visit"], edit, site, workers, devices, fee)
                else:
                    need(old.now() < edit["until"])
            row["rise"] = rec(base.call, site, "edit", "new", *shop.HIGH, *base.NORMAL)
            row["rise_carts"] = base.quotes(site, workers)
    finally:
        done.set()
        task.result(timeout=3)
    print(name, [step["visit"]["decisions"][k]["status"] for k in ARMS], flush=True)
    return row


def measure():
    runtime = old.lab.shop.rt
    original = runtime.store

    def uncached(*args, **kwargs):
        return original(*args, **(kwargs | {"bytecode": False}))

    with (
        patch.object(runtime, "store", uncached),
        TemporaryDirectory() as tmp,
        patch.multiple(
            base,
            ARMS=tuple(ARMS),
            CASES=CASES,
            sources=sources,
            run_case=partial(trial, Path(tmp)),
        ),
    ):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as f:
        f.write(raw)
    print(len(raw), digest(raw))

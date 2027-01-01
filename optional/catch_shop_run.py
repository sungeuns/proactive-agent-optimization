"""Opt-in WooCommerce and six virtual screens. Hold starts at seller save."""

import sys
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from tools import offerwatch_catch as catch

from . import lantern_latch_pulse_gap_window_overlap_run_shop_run as trial
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, shop, old, rec = trial.base, trial.shop, trial.old, trial.rec
SKU, CAP, SERIES = shop.SKU, shop.CAP, shop.SERIES
FILE = ROOT / "results/measured/catch-shop.json"
PLAN = ROOT / "research/catch-shop-plan.ko.md"
PLAN_SHA = "9e1f69b8225ef119625b3341ef639ed7ffb5eea521a81e86415bd53d712086be"
ARMS = ("html", "history", "frequent", "on_drop", "pair", "repeat")
CASES = (
    ("direct", (120000, 120000, 99000)),
    ("hidden", (99000, 120000, 99000)),
    ("short", (120000, 99000, 120000)),
    ("lasting", (120000, 99000, 99000)),
    ("rebound", (120000, 98000, 99000)),
    ("further", (120000, 99000, 98000)),
    ("offline_short", (120000, 99000, 120000)),
    ("double_loss", (120000, 99000, 99000)),
    ("reconnect", (120000, 99000, 99000)),
    ("equal", (99000, 100000, 99000)),
    ("shipping", (120000, 120000, 99000)),
    ("withdrawn", (120000, 120000, 99000)),
    ("late", (120000, 120000, 99000)),
)


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "fixture": digest(canonical(trial.sources())),
        "sender": digest(Path(catch.__file__).read_bytes()),
        "runner": digest(Path(__file__).read_bytes()),
    }


def publisher(tables):
    tick = len(tables) - 1
    docs = {}
    if tick != 1:
        docs["history"] = trial.client.publish("run", SERIES, tables).decode()
    docs["html"] = trial.client.publish("html", SERIES, tables).decode()
    if tick:
        for arm in ("pair", "repeat"):
            docs[arm] = catch.publish(
                SERIES, tick, [v for _, v in tables], repeat=arm == "repeat"
            ).decode("ascii")
    return docs


def accepts(arm, case, tick, public):
    if tick == 0:
        return arm not in ("pair", "repeat")
    if arm in ("html", "history"):
        return tick == 2
    if tick == 1 and case in ("offline_short", "reconnect"):
        return False
    if arm == "frequent":
        return True
    if case == "double_loss" or (tick == 1 and case in ("rebound", "further")):
        return False
    return bool(public["repeat" if arm == "repeat" else "pair"])


def message(body, times, seen):
    tick = len(times) - 1
    args = (body.encode("ascii"), SERIES, SKU, CAP, 0, tick)
    fresh = catch.candidate(*args, seen)
    ticket = None
    if fresh is not None:
        seen, total = fresh
        need(0 < seen <= tick)
        ticket = trial.client.view(
            "review", observed=times[tick], over_at=times[seen - 1], total=total
        )
    need(catch.candidate(*args, seen) is None)
    return {"seen": seen, "ticket": ticket, "repeat": None}


def visit(folder, name, order, tables, users, cursors):
    now = tables[-1][0]
    tick = len(tables) - 1
    emission = rec(publisher, tables)
    public = emission[1]
    readers = {}
    for arm in order:
        if not accepts(arm, name, tick, public):
            continue
        if arm in cursors:
            readers[arm] = rec(
                message, public[arm], [t for t, _ in tables], cursors[arm]
            )
            cursors[arm] = readers[arm][1]["seen"]
        else:
            body = public["history" if arm == "history" else "html"]
            readers[arm] = rec(
                trial.local,
                folder / (arm + ".db"),
                body,
                now,
                users[arm] if tick == 0 else None,
            )
    return {"public": emission, "readers": readers}


def decide(view, edit, fault, site, workers, devices, fee):
    if fault == "shipping":
        with patch.object(base, "PHP", fee):
            view["change"] = rec(
                base.call, site, "edit", "new", *shop.LOW, *base.NORMAL
            )
            view["carts"] = base.quotes(site, workers)
    else:
        if fault == "late":
            old.until(edit["at"] + 1500)
        view["carts"] = base.quotes(site, workers)
    quote = view["carts"][SKU][1]
    view["firm"] = min(edit["at"] + 5000, edit["until"])
    view["consent"] = fault != "withdrawn"
    decisions = view["decisions"] = {}
    for arm, (_, screen, _) in devices.items():
        ticket = view["readers"][arm][1]["ticket"] if arm in view["readers"] else None
        now = old.now()
        status = shop.gate.check(
            ticket,
            quote,
            sku=SKU,
            cap=CAP,
            observed=edit["at"] // 1000,
            sale=edit["until"],
            firm=view["firm"],
            now=now,
            consent=view["consent"],
        )
        log = decisions[arm] = {"at": now, "status": status}
        if status == "ready":
            key = old.panel(((SKU, ticket["total"]),))
            need(key in old.PANELS)
            log.update(key=key, send=rec(screen.send, key, timeout=3500))
    old.until(max(view["firm"] + 10, old.now() + 850))


def run_case(root, site, workers, screens, index, name, amounts):
    folder = root / str(index)
    folder.mkdir(mode=0o700)
    main, fee = site.dir / "trial.php", site.dir / "fees.php"
    if not index:
        main.write_bytes(shop.php())
        fee.write_bytes(shop.php(True))
    offset = index % len(ARMS)
    order = ARMS[offset:] + ARMS[:offset]
    row = {"case": name, "order": order, "screens": {}, "steps": []}
    devices = {}
    for arm in order:
        k = (index + ARMS.index(arm)) % len(ARMS)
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
        cursors = {"pair": -1, "repeat": -1}
        with patch.object(base, "PHP", main):
            start = old.now()
            for tick, value in enumerate(amounts):
                old.until(start + 6000 * tick)
                change = rec(base.call, site, "edit", "new", value, 99000, *base.NORMAL)
                carts = base.quotes(site, workers)
                edit = change[1]
                step = {"edit": change, "carts": carts}
                row["steps"].append(step)
                board = shop.lab.prior.lab.source.live.checked(edit, carts)[1]
                at = edit["at"] // 1000
                tables.append((at, board))
                if not tick:
                    row["users"] = {
                        arm: {
                            "sku": SKU,
                            "series": SERIES,
                            "cap": CAP,
                            "stop": at + 120,
                            "mode": "run" if arm == "history" else "html",
                            "wait": True,
                        }
                        for arm in ARMS
                        if arm not in cursors
                    }
                need(old.now() // 1000 < tables[0][0] + 120)
                view = step["visit"] = visit(
                    folder, name, order, tables, row["users"], cursors
                )
                if tick:
                    decide(
                        view,
                        edit,
                        name if tick == 2 else None,
                        site,
                        workers,
                        devices,
                        fee,
                    )
                need(old.now() < edit["until"])
            row["rise"] = rec(base.call, site, "edit", "new", *shop.HIGH, *base.NORMAL)
            row["rise_carts"] = base.quotes(site, workers)
    finally:
        done.set()
        task.result(timeout=3)
    print(
        name,
        [
            [step["visit"]["decisions"][k]["status"] for k in ARMS]
            for step in row["steps"][1:]
        ],
        flush=True,
    )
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
            ARMS=ARMS,
            CASES=CASES,
            sources=sources,
            run_case=partial(run_case, Path(tmp)),
        ),
    ):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))

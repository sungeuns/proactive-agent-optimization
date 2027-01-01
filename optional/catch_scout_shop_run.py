"""Opt-in WooCommerce lab. Actual stdio notices and two independent metadata clocks."""

import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from . import catch_follow_shop_run as lab
from . import catch_wake_share as share
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

trial, fixture, wire = lab.trial, lab.sources, share.wire
base, shop, old, rec = trial.base, trial.shop, trial.old, trial.rec
SKU, SERIES = trial.SKU, trial.SERIES
FILE = ROOT / "results/measured/catch-scout-shop.json"
PLAN = ROOT / "research/catch-scout-shop-plan.ko.md"
PLAN_SHA = "adbe0d7f8c4eefa6e96a43b6efb6f8330c208a5690b4079f09d7acfb73205b2d"
APP_SHA = "2b5040cc41c36cb877c3a8d05c8352ef9629a6e7932fee39542ae2481f5975a3"
ARMS = (
    "html_event",
    "table_event",
    "follow_event",
    "html_fast",
    "table_fast",
    "follow_fast",
    "follow_slow",
    "follow_poll",
)
DIRECT, SHORT, HIDDEN = (
    (120000, 120000, 99000),
    (120000, 99000, 120000),
    (99000, 120000, 99000),
)
CASES = (
    ("direct", DIRECT),
    ("short", SHORT),
    ("hidden", HIDDEN),
    ("drop_short", SHORT),
    ("drop_aligned", SHORT),
    ("drop_lasting", (120000, 99000, 99000)),
    ("drop_last", DIRECT),
    ("delay_short", SHORT),
    ("delay_last", DIRECT),
    ("burst", (120000, 99000, 99000)),
    ("outage", SHORT),
    ("back", HIDDEN),
    ("same", (99000, 99000, 99000)),
    ("equal", (99000, 100000, 99000)),
    ("shipping", DIRECT),
    ("withdrawn", DIRECT),
)
PERIODS = {"fast": 300, "slow": 5000}


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA and digest(share.app()) == APP_SHA)
    return {
        "plan": PLAN_SHA,
        "seller": APP_SHA,
        "client": digest(Path(wire.__file__).read_bytes()),
        "runner": digest(Path(__file__).read_bytes()),
        "fixture": digest(canonical(fixture())),
    }


def publish(folder, tables):
    bodies = lab.publisher("scout", tables)
    for fmt in ("html", "table", "follow"):
        tmp = folder / (fmt + ".new")
        tmp.write_bytes(bodies[fmt].encode())
        tmp.replace(folder / (fmt + ".body"))
    return bodies


def read(folder, key, at, user=None):
    mode = key.split("_")[0]
    where = folder / key
    body = (folder / (mode + ".body")).read_bytes().decode()
    first = lab.receive(where / (mode + ".db"), mode, at, body, user)
    need(first == lab.client.view("stored"))
    result = lab.recover(where, mode, at, body)
    return result | {"sha256": digest(body.encode()), "bytes": len(body.encode())}


def observe(row, site, workers, folder, tables, total):
    change = rec(base.call, site, "edit", "new", total, 99000, *base.NORMAL)
    carts = base.quotes(site, workers)
    edit = change[1]
    board = shop.lab.prior.lab.source.live.checked(edit, carts)[1]
    tables.append((edit["at"] // 1000, board))
    step = {
        "edit": change,
        "carts": carts,
        "visit": {"public": rec(publish, folder, tables)},
    }
    row["steps"].append(step)
    return edit, step["visit"]


def metadata(client):
    return client.read(wire.source.LATEST, monotonic() + 3)


def timer(client, kind, anchor, initial, records, queue, stop):
    interval = PERIODS[kind]
    due = anchor + interval
    previous = initial
    while not stop.wait(max(0, due - old.now()) / 1000):
        record = rec(metadata, client)
        records.append(record)
        if record[1] != previous:
            previous = record[1]
            queue.put((kind, lab.client.decode(previous.encode())["end"], record[2]))
        due += interval


def routing(name, tick, notice):
    # Only dispatch to a watch is perturbed. The seller and monitor stay live.
    black = tick == 1 and name in ("hidden", "outage")
    affected = tick == (2 if name.endswith("_last") else 1)
    if black or (affected and (name.startswith("drop_") or name == "back")):
        return black, []
    if affected and name.startswith("delay_"):
        return False, [notice + 1500]
    if tick == 1 and name == "burst":
        return False, [notice + i * 8 for i in range(12)]
    return False, [notice]


def accepts(key, kind):
    policy = key.split("_")[1]
    if kind == "event":
        return policy != "poll"
    return policy == kind or (kind == "fast" and policy == "poll")


def decide(view, batch, edit, devices, job):
    q = None
    if job:
        batch["cart"] = job.result()
        q = batch["cart"][1]
    now = old.now()
    for key, (_, record, _) in batch["readers"].items():
        ticket = record["ticket"]
        status = shop.gate.check(
            ticket,
            q,
            sku=SKU,
            cap=trial.CAP,
            observed=edit["at"] // 1000,
            sale=edit["until"],
            firm=view["firm"],
            now=now,
            consent=view["consent"],
        )
        decision = view["decisions"][key] = {"at": now, "status": status}
        if status == "ready":
            panel = old.panel(((SKU, ticket["total"]),))
            need(panel in old.PANELS and old.now() + 3630 < view["firm"])
            decision.update(
                key=panel, send=rec(devices[key][1].send, panel, timeout=3500)
            )


def dispatch(row, view, edit, tick, queue, folder, site, workers, devices, fee):
    name = row["case"]
    at = edit["at"] // 1000
    black, notices = routing(name, tick, view["notice"][2])
    consent = not (tick == 2 and name == "withdrawn")
    view.update(
        firm=min(edit["at"] + 5000, edit["until"]),
        consent=consent,
        decisions={},
        batches=[],
    )
    shipping = tick == 2 and name == "shipping"
    schedule = [(stamp, "event") for stamp in notices]
    waiting = set(PERIODS)
    remaining = set(row["order"])
    pending = []
    with patch.object(base, "PHP", fee if shipping else base.PHP):
        if shipping:
            view["change"] = rec(
                base.call, site, "edit", "new", *shop.LOW, *base.NORMAL
            )
        while schedule or waiting or pending:
            need(old.now() < edit["until"] - 100)
            while True:
                try:
                    kind, end, when = queue.get_nowait()
                except Empty:
                    break
                need(kind in waiting and end == at)
                waiting.remove(kind)
                schedule.append((when, kind))
            schedule.sort()
            if schedule and schedule[0][0] <= old.now():
                due, kind = schedule.pop(0)
                keys = [
                    k
                    for k in row["order"]
                    if k in remaining and accepts(k, kind) and not black
                ]
                remaining.difference_update(keys)
                batch = {"kind": kind, "due": due, "at": old.now(), "readers": {}}
                view["batches"].append(batch)
                if keys:
                    batch["readers"] = {k: rec(read, folder, k, at) for k in keys}
                    batch["auth"] = old.now()
                    approved = consent and any(
                        r[1]["ticket"] for r in batch["readers"].values()
                    )
                    if approved and batch["auth"] < view["firm"]:
                        pending.append(
                            (batch, workers.submit(rec, base.call, site, "quote", SKU))
                        )
                    else:
                        decide(view, batch, edit, devices, None)
            for batch, job in pending.copy():
                if job.done():
                    decide(view, batch, edit, devices, job)
                    pending.remove((batch, job))
            sleep(0.001)
    for key in remaining:
        view["decisions"][key] = {"at": old.now(), "status": "empty"}
    old.until(max(view["firm"] + 10, old.now() + 850))


def session(row, folder, app, site, workers, devices, fee, pair):
    tables = []
    edit, registration = observe(row, site, workers, folder, tables, pair[0])
    at = edit["at"] // 1000
    row["users"] = {}
    registration["readers"] = {}
    for key in row["order"]:
        (folder / key).mkdir(mode=0o700)
        mode = key.split("_")[0]
        user = {"sku": SKU, "series": SERIES, "cap": trial.CAP, "stop": at + 120}
        if mode != "follow":
            user.update(mode="html" if mode == "html" else "run", wait=True)
        row["users"][key] = user
        registration["readers"][key] = rec(read, folder, key, at, user)
    stop = Event()
    queue = SimpleQueue()
    with ExitStack() as stack, ThreadPoolExecutor(2) as pool:
        clients = {
            k: stack.enter_context(
                wire.connect(
                    SERIES,
                    folder / "follow.body",
                    monotonic() + 8,
                    app=app,
                    subscribe=k == "event",
                )
            )
            for k in ("event", *PERIODS)
        }
        logs = row["polls"] = {k: [rec(metadata, clients[k])] for k in PERIODS}
        anchor = row["anchor"] = old.now()
        timers = [
            pool.submit(
                timer, clients[k], k, anchor, logs[k][0][1], logs[k], queue, stop
            )
            for k in PERIODS
        ]
        try:
            offset = 3850 if row["case"] == "drop_aligned" else 5300
            for tick in (1, 2):
                old.until(anchor + offset + 6000 * (tick - 1))
                edit, view = observe(row, site, workers, folder, tables, pair[tick])
                view["notice"] = rec(clients["event"].wait, monotonic() + 3)
                need(view["notice"][1])
                dispatch(
                    row, view, edit, tick, queue, folder, site, workers, devices, fee
                )
        finally:
            stop.set()
            for job in timers:
                job.result(timeout=5)
        row["stopped"] = old.now()
        row["traffic"] = {k: c.stats.copy() for k, c in clients.items()}


def run_case(root, site, workers, screens, index, name, pair):
    folder = root / str(index)
    folder.mkdir(mode=0o700)
    app = root / "seller.pyz"
    main, fee = site.dir / "trial.php", site.dir / "fees.php"
    if not index:
        main.write_bytes(shop.php())
        fee.write_bytes(shop.php(True))
        app.write_bytes(share.app())
    need(digest(app.read_bytes()) == APP_SHA)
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
        {k: r["samples"] for k, r in row["screens"].items()},
        started,
        done,
    )
    try:
        need(started.wait(2))
        with patch.object(base, "PHP", main):
            session(row, folder, app, site, workers, devices, fee, pair)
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
    with (
        patch.object(trial, "run_case", run_case),
        patch.multiple(lab, ARMS=ARMS, CASES=CASES, sources=sources),
    ):
        return lab.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    initial = sources()
    doc = measure()
    need(doc["sources"] == initial == sources())
    raw = canonical(doc)
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))

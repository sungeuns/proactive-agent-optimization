"""Clocked comparison on isolated local Woo, DBus and X servers. No human recipients."""

import base64
import json
import multiprocessing
import sys
import tempfile
import zlib
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_delivery as delivery

from . import catch_renew as r
from . import catch_renew_equal as visible

need, exact, echo, w, lab, live = r.need, r.exact, r.echo, r.w, r.lab, r.live
SKUS = r.SKUS
MODES = ("html", "date", "probe", "markup", "packet")
CASES = ("A", "B", "fare")
OUTPUT = r.FILE.with_name("catch-renew-delivery.json")
PLAN = r.PLAN.with_name("catch-renew-delivery-plan.ko.md")
PHP = Path(__file__).with_suffix(".php")
BASE = {"store": r.STORE, "scope": "lab-renew"}
TRUST = {"consent": True, "origin_current": True, "kr_single": True}
as_dict = r.prev.parent.view
wait = live.prior.wait


def worker():
    raw = r.shop.replace(
        r.server.worker(),
        b"'echo','tune'",
        b"'prepare','early','late','discount','fragments','echo','tune'",
    )
    return r.shop.replace(
        raw,
        b"$data = ow_echo_run($op);",
        b"require $lab.'/returns.php'; $data = ow_returns_run($op);",
    )


class Store(r.server.Store):
    def __init__(self, site, stack):
        lab.shop.woo._check(site)
        with (site.root / "returns.php").open("xb") as f:
            f.write(PHP.read_bytes())
        raw = r.window()
        with patch.object(r.shop, "windows", lambda: raw):
            super().__init__(site, stack)


def sources():
    return {
        "previous": r.sources(),
        "files": [
            live.trial.digest(p)
            for p in (
                PLAN,
                PHP,
                __file__,
                visible.__file__,
                delivery.__file__,
                delivery.calendar.__file__,
                delivery.ledger.__file__,
            )
        ],
        "worker": lab.digest(worker()),
    }


def packet(readings):
    lines = [delivery.calendar.HEADER]
    for item in readings:
        for product in w.read(item.raw):
            p = product["prices"]
            lines.append(
                ",".join(
                    [
                        product["sku"],
                        str(item.requested_ms),
                        str(item.observed_ms),
                        p["regular_price"],
                        p["price"],
                    ]
                )
            )
    return delivery.calendar.pack(("\n".join(lines) + "\n").encode())


def candidates(doc, history, current):
    """Independent choices at the same four-cart ceiling. The compact lane uses a real claim."""
    t = doc["t"]
    pages = doc["html"]
    ids = doc["ids"]
    units = {}
    recent = []
    for sku, text in pages.items():
        price, tag, script = text.partition("<script ")
        sale, unit = r.markup.bridge.html_price(price)
        need(sale and unit + 4000 <= 100000)
        units[sku] = unit
        product = r.markup.reader.product(
            (tag + script).encode(),
            sku,
            "http://offerwatch.invalid/?product=notice-" + sku[3:],
        )
        need(product["unit"] == unit and product["status"] == "timed")
        if product["start_ms"] > t - 12000:
            recent.append(sku)
    local = {}
    checkpoints = []
    for read in history:
        local = r.renew.observe(
            read,
            store=r.STORE,
            now_ms=read.observed_ms,
            origin_current=True,
            previous=local or None,
        )
        checkpoints.append(local["regular"])
    notes = visible.markup(checkpoints[-1])
    html_records = visible.parse(notes, ids)

    def order(names):
        return sorted(names, key=lambda n: (units[n], n))[:4]

    def choose(records):
        return order(
            [
                n
                for n, p in records.items()
                if p["from_ms"] > t - 12000
                and p["to_ms"] < current.requested_ms
                and p["unit"] > units[n]
            ]
        )

    return {
        "html": order(units),
        "date": order(recent),
        "probe": choose(checkpoints[1]),
        "markup": choose(html_records),
        "local": choose(checkpoints[-1]),
    }, notes.decode()


def observe(site, proxy, until, guard=lambda: True):
    item = echo.read(
        store=r.STORE,
        approved=site.approved,
        fetch=proxy.route("direct"),
        consent=guard,
        until_ms=until,
    )
    need(item is not None)
    return item


def new_process(fn, *args, **kwargs):
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        return pool.submit(fn, *args, **kwargs).result(timeout=4)


def evidence(frames, answers, t):
    outcomes = {}
    for n, a in answers.items():
        if a["status"] != "matched":
            continue
        row = frames[n]["packet"]
        grade = r.screen.grade(row, t, t + 5000)
        if grade["timely"] and not grade["wrong"] and not grade["unknown"]:
            outcomes[n] = {
                "first_ms": row["first"],
                "last_ms": row["last"],
                "clear_ms": row["clear"],
                "total": a["total"],
            }
    return outcomes


def exercise(site, proxy, boards, folder, doc):
    t = doc["t"]
    db = folder / "device.sqlite"
    state = folder / "private.sqlite"

    def invoke(op, data=None):
        return live.device.device(db, op, data)

    settings = live.config([], [t])
    settings["policy"].update(skus=SKUS, visits=1, grace_ms=900)
    exact(invoke("start", settings)["times_ms"], [t])
    wait(t - 16800)
    doc["activated"] = site.tick()
    wait(t - 12000)
    doc["opened"] = new_process(
        delivery.open_watch,
        state,
        **BASE,
        approved=site.approved,
        watches=r.settings(t)["watches"],
        until_ms=t + 10000,
        consent=True,
        kr_single=True,
    )
    history = []
    for phase, at in (("initial", 11000), ("early", 7000), ("late", 4200)):
        if phase != "initial":
            wait(t - at - 1300)
            doc[phase + "_ids"] = site._call(phase)
        wait(t - at)
        obs = observe(site, proxy, t - at + 1000)
        history.append(obs)
        doc[phase] = as_dict(obs)
        doc[phase + "_bills"] = list(site.jobs.map(site.cart, SKUS))
    wait(t - 2750)
    exact(site._call("discount"), doc["ids"])
    start = lab.now()
    length = site._call("fragments")
    raw = (site.lab / "pages.json").read_bytes()
    need(len(raw) == length)
    doc.update(html=w.read(raw), html_ms=[start, lab.now()])
    for b in boards.values():
        b.start()
    wait(t)
    auth = invoke("take")
    need(auth["status"] == "catalog" and auth["path"] == lab.catalog.path(SKUS))
    ticket = {"ticket": auth["ticket"]}

    def guard():
        return invoke("guard", ticket)["status"] == "current"

    first = observe(site, proxy, t + 1000, guard)
    doc["first"] = as_dict(first)
    exact(
        invoke(
            "scan",
            ticket | {"products": w.read(first.raw), "checked_ms": first.observed_ms},
        ),
        {"status": "checkouts", "skus": SKUS},
    )
    selected, doc["visible"] = candidates(doc, history, first)
    data = packet([*history, first])
    doc["packet"] = data.decode()
    decision = delivery.claim(state, first, data, **BASE, **TRUST, limit=4)
    token = decision.pop("ticket")
    doc["claimed"] = lab.now()
    need(token and not decision["deferred"])
    selected["packet"] = decision["check"]
    doc["selected"] = selected
    doc["bills"] = list(site.jobs.map(site.cart, SKUS))
    entries = doc["entries"] = {}
    for bill in doc["bills"]:
        detail = live.quote(bill)
        verified = invoke("quote", ticket | detail)
        need(verified["status"] == "verified")
        entries[bill["sku"]] = {"bill": detail, "verified": verified}
    if doc["case"] == "fare":
        site.tune(95000)
        doc["change_ms"] = lab.now()
    last = observe(site, proxy, t + 1000, guard)
    doc["last"] = as_dict(last)
    for entry in entries.values():
        entry["guard"] = invoke("guard", ticket)
    doc["now"] = lab.now()
    common = r.renew.private.review_selected(
        last, store=r.STORE, entries=entries, now_ms=doc["now"], **TRUST
    )
    data2 = packet([*history, last])
    doc["packet2"] = data2.decode()
    delivery_entries = {n: entries[n] for n in selected["packet"]}
    armed = delivery.arm(
        state,
        first,
        data,
        last,
        data2,
        ticket=token,
        entries=delivery_entries,
        **TRUST,
        **BASE,
    )
    doc.update(armed=armed, common=common, armed_ms=lab.now())
    for mode in MODES[::-1] if doc["case"] == "B" else MODES:
        for n in selected[mode]:
            a = (armed if mode == "packet" else common)[n]
            if a["status"] != "matched":
                continue
            need(guard())
            if mode == "packet":
                need(delivery.once(state, **BASE, ticket=token, sku=n, consent=True))
            board = boards[n]
            stamp = lab.now()
            need(stamp < min(t + 1000, a["start_before_ms"]))
            ref = live.notify(board.screens[mode], n, a["total"])
            board.sends[mode].append([stamp, ref, lab.now()])
    doc["oracle"] = list(site.jobs.map(site.cart, SKUS))
    need(lab.now() < t + 3000)
    wait(t + 5160)
    frames = {n: b.finish() for n, b in boards.items()}
    doc["frames"] = base64.b64encode(zlib.compress(w.encode(frames).encode())).decode()
    receipts = evidence(frames, armed, t)
    doc["receipts"] = receipts
    doc["completed"] = delivery.finish(
        state, **BASE, ticket=token, receipts=receipts, consent=True
    )
    doc["completed_ms"] = lab.now()
    reopened = observe(site, proxy, t + 5850, guard)
    doc["reopen"] = as_dict(reopened)
    replay = new_process(
        delivery.claim,
        state,
        reopened,
        packet([*history, reopened]),
        **BASE,
        **TRUST,
        limit=4,
    )
    doc["restart_ms"] = lab.now()
    replay.pop("ticket")
    doc["restart"] = replay
    doc["cancel"] = delivery.cancel(state, **BASE)
    need(invoke("cancel")["status"] == "cancelled" and not guard())
    wait(t + 10500)
    doc["closed"] = site.tick()
    doc["log"] = proxy.log


def take(binary, case):
    need(case in CASES)
    doc = {"sources": sources(), "case": case, "images": {}, "templates": {}}
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        boards = {}
        for n in SKUS:
            board = boards[n] = stack.enter_context(r.screen.Screens(MODES))
            with patch.object(
                r.trial, "expected", lambda name, _: r.prev.unit(name) + 4000
            ):
                board.images = r.trial.calibrate(board.screens[MODES[0]], n, [0, 0])
            doc["templates"][n] = {
                k: lab.digest(raw) for k, raw in board.images.items()
            }
            for raw in board.images.values():
                doc["images"][lab.digest(raw)] = base64.b64encode(
                    zlib.compress(raw, 9)
                ).decode()
        raw = worker()
        stack.enter_context(patch.object(r.server, "worker", lambda: raw))
        site = stack.enter_context(r.server.store(Store))
        proxy = stack.enter_context(r.server.proxy(site, binary))
        site.tune(96000)
        t = (lab.now() // 1000 + 24) * 1000
        (site.lab / "returns.json").write_text(w.encode([t // 1000, case]))
        ids = site._call("prepare")
        site.allow(ids)
        doc.update(t=t, ids=ids)
        exercise(site, proxy, boards, folder, doc)
    return doc | {"before": site.before, "after": site.after, "versions": site.versions}


def main(args):
    if args:
        need(len(args) == 2 and args[0] == "--measure" and not OUTPUT.exists())
        folder = OUTPUT.parents[2] / "artifacts"
        for case in CASES:
            target = folder / ("renew-display-" + case + ".json")
            need(not target.exists())
            doc = take(args[1], case)
            with target.open("xb") as f:
                f.write(w.encode(doc).encode())
            print(case, doc["completed"], doc["restart"], flush=True)
        return
    from .catch_renew_delivery_review import verify

    print(verify(json.loads(OUTPUT.read_bytes())))


if __name__ == "__main__":
    main(sys.argv[1:])

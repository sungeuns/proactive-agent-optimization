"""Real Woo save hooks and private MCP processes, one price scope per guest."""

import hashlib
import json
import os
import socket
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_reprice as link
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_intraday_cases as plan
from . import catch_renew_reprice_live as store
from .catch_renew_floor_live import HERE, lab, nd, runtime, shop, wire
from .catch_renew_reprice_live import MS, NS, need, observation, sleep_until, stamp

agent = plan.a
APP = Path("/lab/cart.pyz")
SKU = plan.KEY[1]


def run(ctx, desk, pool, scene, number, rep):
    ask = ctx[0]

    def save(total, stock):
        r = ask("shelf", op="span_save", sku=SKU, total=total, available=stock)
        need(
            r["saved"] == [total, stock]
            and len(r["events"]) == 1
            and r["events"][0][1:] == [total, stock]
        )
        return r

    def confirm(event):
        entry = observation(ctx, SKU)
        bill = entry[2]["bill"]
        amount, available = event["saved"]
        need(
            (bill["status"] == 201 and bill["total"] == amount)
            if available
            else bill["status"] == 400
        )
        return entry

    def phase(steps):
        result = []
        for total, stock, wait in steps:
            save_event = save(total, stock)
            result.append([save_event, confirm(save_event)])
            sleep_until((save_event["events"][0][0] + wait) * MS)
        return result

    def edit(add):
        return ask(
            "shelf",
            op="rp_edit",
            sku=SKU,
            area=plan.KEY[2],
            add=add,
            notify=plan.KEY[2],
            extra=1,
        )

    prior = phase(plan.first(scene))
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        records = []
        readers = []
        day = stamp() // agent.a.DAY
        week = plan.history(scene, day)
        for i in range(10):
            fmt, kind = plan.order(number, i, rep)
            folder = home / str(i)
            folder.mkdir(mode=0o700)
            db = folder / "watch.db"
            public = folder / "seller"
            link.update(public, agent.PENDING)
            link.update(folder / agent.FILE, week)
            watch = (agent.a.WATCH + f"\nDemo,{SKU},63122,100000,5000\n").encode()
            agent.enroll(db, watch, consent=True, minimum=plan.METHODS[kind])
            with agent.db.device(db) as d:
                joined = d["created"]
            readers.append((db, public))
            records.append(
                {"screen": i, "format": fmt, "method": kind, "joined": joined}
            )

        def boot(paths):
            manager = link.listen(APP, *paths)
            host = manager.__enter__()
            stack.push(manager)
            need(host.items() == [])
            return host

        people = list(pool.map(boot, readers))
        ready = NS()
        if scene == "joined_high":
            sleep_until((records[-1]["joined"] + plan.WAIT) * MS)
        moves = phase(plan.STEPS[scene])
        need(all(d.state() == "blank" for d in desk))
        final = save(plan.LOW, 1)
        start = final["events"][0][0]
        expiry = start + plan.SPAN
        need(day == start // agent.a.DAY)
        saves = [x[0] for x in prior + moves] + [final]
        meta = {
            "scene": scene,
            "prior": prior,
            "ready": ready,
            "moves": moves,
            "start": start,
            "final": final,
            "history": hashlib.sha256(week).hexdigest(),
        }

        def pipeline():
            meta["fresh"] = confirm(final)
            meta["edit"] = edit(True) if scene == "fee" else None

            def handle(r):
                i, kind = r["screen"], r["method"]
                host = people[i]
                db, file = readers[i]
                raw = plan.body(saves, r["format"], kind)
                r["source"] = [len(raw), hashlib.sha256(raw).hexdigest()]
                r.update(
                    cart=None,
                    again=None,
                    revoked=None,
                    claim=None,
                    end=None,
                    issued=None,
                    timeout=None,
                    published=None,
                    at=None,
                    woke=False,
                    items=[],
                )
                if scene == "lost" and kind != "retry":
                    need(not host.items())
                    return
                sleep_until(
                    (start + (500 if scene == "lost" else plan.LAG.get(scene, 0))) * MS
                )
                link.update(file, raw)
                r["published"] = NS()
                if stamp() >= start + 2550:
                    r["items"] = host.items()
                    r["at"] = NS()
                    return
                r["woke"] = host.wake(max(0, (start + 2550 - stamp()) / 1000))
                r["items"] = host.items()
                r["at"] = NS()
                if not r["woke"] or not r["items"] or stamp() >= start + 2550:
                    return
                if scene == "withdraw":
                    r["revoked"] = agent.revoke(db)
                r["cart"] = observation(ctx, SKU)
                r["again"] = host.items()
                bill = r["cart"][2]["bill"]
                raw_cart = (
                    agent.a.CART
                    + f"\nDemo,{SKU},63122,{len(saves)},{r['cart'][1] // MS},{bill['total']},1\n"
                ).encode()
                r["claim"] = agent.resolve(db, file, raw_cart)
                r["end"] = host.items()
                if r["claim"]["status"] != "claimed":
                    return
                need(not r["end"] and r["again"] == r["items"])
                at = NS()
                if at // MS < start + 2550:
                    timeout = duration(expiry, at // MS)
                    need(timeout)
                    r["timeout"] = timeout
                    hint = desk[i].send(SKU, timeout)
                    r["issued"] = [at, NS(), hint]

            list(pool.map(handle, records))

        job = pool.submit(pipeline)
        frames = []
        for j in range(166):
            sleep_until((start + j * 25) * MS)
            frames.append([[NS(), screen.state()] for screen in desk])
        job.result()
        need(all(d.state() == "blank" for d in desk))
        meta["reset"] = edit(False) if scene == "fee" else None
        meta["restored"] = phase([plan.H[:2] + (0,)])[0]
        print(
            scene,
            "events",
            len(saves),
            "display",
            sum(bool(r["issued"]) for r in records),
            flush=True,
            file=sys.stderr,
        )
        return {**meta, "lanes": records, "frames": frames}


def study(root, mode):
    rep = mode == "repeat"
    with ExitStack() as stack:
        ctx = stack.enter_context(lab.service(root))
        ask, meta, _, _, log = ctx
        ids = ask("shelf", op="rp_create")
        meta["catalog"] = ids
        ctx = (ask, meta | {"ids": ids}, *ctx[2:])
        screens = [stack.enter_context(nd.desktop()) for _ in plan.LANES]
        meta.update(store.capture(screens))
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=12))
        cases = list(plan.STEPS)
        meta["runs"] = [
            run(ctx, screens, pool, scene, i, rep)
            for i, scene in enumerate(cases[::-1] if rep else cases)
        ]
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
    return meta


def main(mode):
    need(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and HERE == Path("/lab/optional")
    )
    need(mode in ("first", "repeat"))
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    shelf = lab.SHELF.read_text()
    anchor = "if ($input['op']==='close')"

    def fragment(name):
        return "\n".join(
            (HERE / ("catch_renew_" + k + name + ".php"))
            .read_text()
            .removeprefix("<?php")
            for k in (("reprice",) if name else ("reprice", "intraday"))
        )

    edge = lab.EDGE.read_text()
    guard = "/^OW-[A-H]$/D"
    pos = "if ($path!=='lab-quote')"
    need(
        src.count(tag)
        == shelf.count(anchor)
        == edge.count(guard)
        == edge.count(pos)
        == 1
    )
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(lab, "EDGE", Path(tmp) / "edge.php"),
    ):
        lab.EDGE.write_text(
            edge.replace(guard, "/^RP-(0[1-9]|1[0-2])$/D").replace(
                pos, fragment("_rate") + pos
            )
        )
        for source, dest in [
            ("reprice_events", "events"),
            ("rateshift_hooks", "previous"),
        ]:
            (runtime.HERE / (dest + ".php")).write_bytes(
                (
                    Path("/lab/tools") / ("offerwatch_renew_" + source + ".php")
                ).read_bytes()
            )
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(anchor, fragment("") + anchor)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        meta = study(root, mode)
    print(wire(meta).decode())


if __name__ == "__main__":
    main(sys.argv[1])

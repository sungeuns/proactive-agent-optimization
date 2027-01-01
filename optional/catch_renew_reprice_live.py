"""Private WooCommerce, opt-in SQLite watches, ten independent MCP subscriptions."""

import base64
import hashlib
import json
import os
import socket
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_reprice as link
from tools import offerwatch_renew_roster as roster

from .catch_renew_floor_live import (
    HERE,
    MS,
    lab,
    nd,
    need,
    runtime,
    shop,
    sleep_until,
    wire,
)

APP = Path("/lab/cart.pyz")
SKUS = [f"RP-{i:02d}" for i in range(1, 13)]
TESTS = [("normal", k) for k in SKUS] + list(
    zip(
        ["silent", "wrong", "flat", "withdraw", "late", "after"], SKUS[1:7], strict=True
    )
)
LANES = list(product(["html", "json"], ["current", "one", "named", "all", "before"]))
ZONE = "63122"
OTHER = "04524"
NS = time.time_ns


def stamp():
    return NS() // MS


def capture(screens):
    s = screens[0]
    templates = {s.stable(): "blank"}
    images = {"blank": base64.b64encode(zlib.compress(s.pixels())).decode()}
    for sku in SKUS:
        nd.PANEL[sku] = ("OfferWatch   /   " + sku, "배송비 포함 100,000원")
        hint = s.send(sku)
        key = s.stable(next(iter(templates)))
        need(key not in templates)
        templates[key] = sku
        images[sku] = base64.b64encode(zlib.compress(s.pixels())).decode()
        s.close(hint)
        need(s.stable() == next(iter(templates)))
    for screen in screens:
        screen.templates = templates
        need(screen.state() == "blank")
    return {"images": images, "templates": templates}


def observation(ctx, sku, zone=ZONE):
    t = NS()
    reply = lab.run_one(ctx, "one", sku, zone, 0)
    return [t, NS(), reply]


def record(sku, rev, observed, until):
    bill = observed[2]["bill"]
    need(bill["status"] == 201 and bill["fee"] == 0 and bill["unit"] == 96000)
    return [
        "Demo",
        sku,
        ZONE,
        rev,
        observed[1] // MS,
        bill["unit"],
        bill["shipping"],
        1,
        until,
    ]


def offer(sku, high, low, expiry):
    rows = [record(sku, 3, low, expiry)]
    if high:
        rows.insert(0, record(sku, 2, high, low[1] // MS))
    return rows


def enroll(pool, stack, home, base, mode, sku):
    rows = [record(k, 1, base[k], base[k][1] // MS + 29000) for k in SKUS]

    def boot(index):
        private = home / str(index)
        private.mkdir(mode=0o700)
        db, csv, caps = [private / x for x in ("local.db", "terms.csv", "allow.csv")]
        caps.write_text(roster.LIMITS + "\n" + "".join(f"{k},100000\n" for k in SKUS))
        caps.chmod(0o600)
        csv.write_bytes(
            link.csv(rows[:1])
            + b"".join(link.csv([row]).split(b"\n", 1)[1] for row in rows[1:])
        )
        need(roster.enroll(db, csv, caps, True)["count"] == len(SKUS))
        return db, csv

    paths = list(pool.map(boot, range(len(LANES))))
    contexts = [link.listen(APP, *p) for p in paths]

    def open_one(c):
        h = c.__enter__()
        stack.push(c)
        need(h.items() == [])
        return h

    readers = list(pool.map(open_one, contexts))
    if mode == "withdraw":
        for db, _ in paths:
            need(roster.revoke(db, sku)["status"] == "revoked")
    return list(zip(paths, readers, strict=True))


def run(ctx, desk, pool, sku, mode, number, rep):
    ask = ctx[0]

    def edit(add, notify=ZONE, extra=1):
        return ask(
            "shelf",
            op="rp_edit",
            sku=sku,
            area=ZONE,
            add=add,
            notify=notify,
            extra=extra,
        )

    baseline = {k: observation(ctx, k) for k in SKUS}
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        people = enroll(pool, stack, home, baseline, mode, sku)
        signal = edit(
            True,
            None if mode == "silent" else OTHER if mode == "wrong" else ZONE,
            int(mode != "flat"),
        )
        truth = {k: observation(ctx, k) for k in (SKUS[::-1] if rep else SKUS)}
        other = observation(ctx, sku, OTHER)
        need(
            other[2]["bill"]["shipping"] == 4000
            and truth[sku][2]["bill"]["shipping"] == 4000 + int(mode != "flat")
        )
        # The extension knows which rule it is about to delete. Delay this read
        # until after the save in one control, without pretending it was earlier.
        pre = None if mode == "after" else observation(ctx, sku)
        clear = edit(False)
        need(clear["scopes"] == [[sku, ZONE]])
        if pre is None:
            pre = observation(ctx, sku)
        low = observation(ctx, sku)
        check_tag = edit(True) if mode == "late" else None
        proof = observation(ctx, sku)
        named = signal["scopes"] == [[sku, ZONE]]
        table = {
            "current": None,
            "named": truth[sku] if named else None,
            "one": truth[sku] if sku == SKUS[0] else None,
            "all": truth[sku],
            "before": pre,
        }
        start = stamp() + 150
        until = start + 4000
        items = []
        for i in range(len(LANES)):
            key = (i + number) % len(LANES)
            fmt, kind = LANES[9 - key if rep else key]
            body = link.pack(offer(sku, table[kind], low, until), fmt)
            items.append(
                {
                    "format": fmt,
                    "method": kind,
                    "bytes": len(body),
                    "sha": hashlib.sha256(body).hexdigest(),
                    "body": body,
                    "screen": i,
                    "issued": None,
                    "cart": None,
                    "again": None,
                }
            )

        def event(r):
            i = r["screen"]
            (_, path), agent = people[i]
            rows = link.unpack(r.pop("body"), r["format"])
            r["start"] = NS()
            link.update(path, link.csv(rows))
            r["published"] = NS()
            # Timeout produces no alert. A diagnostic read below counts missed wakes.
            got = agent.wake(max(0, (start + 2550 - stamp()) / 1000))
            r["at"] = NS()
            r["woke"] = got
            checks = agent.items()
            r["items"] = checks
            if not got or not checks or stamp() >= start + 2550:
                return
            (item,) = checks
            need(
                item["sku"] == sku
                and item["revision"] == 3
                and item["until"] == until
                and len(rows) == 2
            )
            r["cart"] = observation(ctx, sku)
            bill = r["cart"][2]["bill"]
            r["again"] = agent.items()
            if (
                r["again"] == checks
                and bill["status"] == 201
                and bill["total"] == item["total"] == 100000
                and link.proof(*rows, 100000, 1, stamp(), consent=True)
                and stamp() < start + 2550
            ):
                at = NS()
                hint = desk[i].send(sku, 1190)
                r["issued"] = [at, NS(), hint]

        need(stamp() < start and all(d.state() == "blank" for d in desk))
        sleep_until(start * MS)
        work = [pool.submit(event, r) for r in items]
        frames = []
        for j in range(166):
            sleep_until((start + 25 * j) * MS)
            frames.append([[NS(), d.state()] for d in desk])
        for x in work:
            x.result()
        need(all(d.state() == "blank" for d in desk))
        if check_tag:
            reset = edit(False)
        else:
            reset = None
        print(
            mode,
            sku,
            ",".join(r["method"] for r in items if r["issued"]),
            file=sys.stderr,
            flush=True,
        )
        return {
            "scene": mode,
            "sku": sku,
            "start": start,
            "base": baseline,
            "signal": signal,
            "truth": truth,
            "other": other,
            "pre": pre,
            "clear": clear,
            "low": low,
            "edit": check_tag,
            "proof": proof,
            "reset": reset,
            "lanes": items,
            "frames": frames,
        }


def study(root, mode):
    rep = mode == "repeat"
    with ExitStack() as stack:
        ctx = stack.enter_context(lab.service(root))
        ask, meta, _, _, log = ctx
        ids = ask("shelf", op="rp_create")
        meta["catalog"] = ids
        ctx = (ask, meta | {"ids": ids}, *ctx[2:])
        screens = [stack.enter_context(nd.desktop()) for _ in LANES]
        meta.update(capture(screens))
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=len(LANES)))
        cases = TESTS[::-1] if rep else TESTS
        if mode == "smoke":
            cases = [("normal", SKUS[0]), ("silent", SKUS[1])]
        meta["runs"] = [
            run(ctx, screens, pool, k, s, i, rep) for i, (s, k) in enumerate(cases)
        ]
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
    return meta


def main(mode):
    need(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and HERE == Path("/lab/optional")
    )
    need(mode in ("smoke", "first", "repeat"))
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    shelf = lab.SHELF.read_text()
    anchor = "if ($input['op']==='close')"

    def fragment(name):
        return (
            (HERE / ("catch_renew_reprice" + name + ".php"))
            .read_text()
            .removeprefix("<?php")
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

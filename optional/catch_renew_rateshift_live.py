"""Publish prebuilt notices to sparse subscribers in a private network and desktop."""

import base64
import gzip
import hashlib
import json
import os
import random
import socket
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_rateshift as feed

from .catch_renew_floor_live import (
    HERE,
    MS,
    ZONE,
    lab,
    nd,
    need,
    runtime,
    shop,
    sleep_until,
    wire,
)

N = 240
SKUS = [f"RS-{i:03d}" for i in range(N)]
LAST = SKUS[-1]
WINDOW = 3000
STOP = 1600
METHODS = {
    "clean": "unit wake full rule patch",
    "drift": "unit wake full rule patch gap",
    "fee": "patch",
    "withdraw": "patch",
}
SCHEDULE = [
    (s, f, a) for s, v in METHODS.items() for f in ("html", "json") for a in v.split()
]


def profile(rep):
    rng = random.Random(90080 + rep)
    keys = SKUS[:-1].copy()
    rng.shuffle(keys)
    yes = keys[:9] + [LAST]
    values = {sku: rng.randint(95001, 99998) for sku in SKUS}
    values[LAST] = 98000
    caps = {sku: v if sku in yes else v - 1 for sku, v in values.items()}
    prior = (
        values
        | {k: values[k] + 1 for k in yes}
        | {k: values[k] - 1 for k in keys[9:19]}
    )
    return values, caps, prior


def board(t, n):
    return feed.Sheet(
        "lab", ZONE, n, t["rate"], t["min"], tuple(sorted(t["prices"].items()))
    )


def material(old, new, due, fmt, arm):
    if arm == "unit":
        new = replace(new, free=old.free)
    if arm == "rule":
        new = replace(new, prices=old.prices)
    if arm == "wake":
        return [
            (
                f"<p>63122 배송 변경 종료 {due}ms</p>"
                if fmt == "html"
                else f'{{"area":"63122","change":"delivery","until":{due}}}'
            ).encode()
        ]

    def msg(prior, full):
        return feed.publish(feed.packet(prior, new, due, full=full), fmt)

    if arm == "gap":
        return [msg(replace(new, revision=2, free=old.free), False), msg(old, True)]
    return [msg(old, arm == "full")]


def closed(book, sku, cap, packets, fmt, at, arm):
    if arm == "wake":
        need(
            packets[0]
            .decode()
            .endswith(
                f"{at + WINDOW}ms</p>" if fmt == "html" else str(at + WINDOW) + "}"
            )
        )
        return None, True
    for part in packets:
        try:
            next_book, expiry = feed.accept(book, part, fmt, at)
            need(expiry == at + WINDOW)
            return next_book, feed.eligible(book, next_book, sku, cap)
        except feed.Refresh:
            continue
    raise ValueError("Unrepaired update")


def describe(parts):
    return [
        [
            len(p),
            len(gzip.compress(p, compresslevel=6, mtime=0)),
            hashlib.sha256(p).hexdigest(),
        ]
        for p in parts
    ]


def calibrate(screen):
    blank = screen.stable()
    nd.PANEL[LAST] = ("OfferWatch   /   RS-239", "배송비 포함 98,000원")
    screen.templates = {blank: "blank"}
    images = {"blank": base64.b64encode(zlib.compress(screen.pixels())).decode()}
    hint = screen.send(LAST)
    face = screen.stable(blank)
    screen.templates[face] = LAST
    images[LAST] = base64.b64encode(zlib.compress(screen.pixels())).decode()
    screen.close(hint)
    need(screen.stable() == blank)
    return images


def trial(ctx, screen, pairs, pool, books, caps, scene, fmt, arm):
    old = board(books["old" if scene == "drift" else "before"], 1)
    current = board(books["now"], 3)
    start = time.time_ns() // MS + 120
    due = start + WINDOW
    parts = material(old, current, due, fmt, arm)
    packets = [gzip.compress(p, compresslevel=6, mtime=0) for p in parts]

    def clock():
        return time.time_ns() - start * MS

    frames = []
    work = []
    issued = []
    admits = []

    def cycle():
        waiting = []
        for sku, (server, client) in zip(SKUS, pairs, strict=True):
            raw = []
            for j, p in enumerate(packets):
                if j:
                    try:
                        feed.accept(old, raw[-1], fmt, start)
                    except feed.Refresh:
                        client.send(b"full")
                        need(server.recv(32) == b"full")
                    else:
                        raise ValueError("unexpected fallback")
                server.send(p)
                raw.append(gzip.decompress(client.recv(60000)))
            nxt, want = closed(old, sku, caps[sku], raw, fmt, start, arm)
            if want:
                waiting.append((sku, nxt))
            admits.append([clock(), want])
        for sku, nxt in waiting:
            t = clock()
            if t >= STOP * MS:
                break
            result = lab.run_one(ctx, "one", sku, ZONE, 0)
            at = clock()
            bill = result["bill"]
            live = scene != "withdraw" or sku != LAST
            if nxt is None:
                accepted = live and bill["total"] <= caps[sku]
            else:
                accepted = feed.confirm(
                    old,
                    nxt,
                    sku,
                    caps[sku],
                    bill,
                    start + at // MS,
                    due,
                    consent=live,
                    seen=False,
                )
            accepted = accepted and at < STOP * MS
            work.append([sku, t, at, result, accepted])
            if accepted and sku == LAST:
                need(bill["total"] == 98000)
                before = clock()
                hint = screen.send(LAST, 1170)
                issued.append([before, clock(), hint])

    need(clock() < 0 and screen.state() == "blank")
    sleep_until(start * MS)
    task = pool.submit(cycle)
    for j in range(155):
        sleep_until((start + j * 20) * MS)
        frames.append([clock(), screen.state()])
    task.result()
    need(
        screen.stable() == next(k for k, v in screen.templates.items() if v == "blank")
    )
    print(
        scene,
        fmt,
        arm,
        round(admits[-1][0] / MS),
        len(work),
        sum(w[-1] for w in work),
        len(issued),
        file=sys.stderr,
        flush=True,
    )
    return {
        "scene": scene,
        "fmt": fmt,
        "arm": arm,
        "start": start,
        "parts": describe(parts),
        "admits": admits,
        "work": work,
        "issued": issued,
        "frames": frames,
    }


def study(root, mode):
    rep = int(mode == "repeat")
    prices, caps, prior = profile(rep)
    smoke = mode == "smoke"
    with ExitStack() as stack:
        ctx = stack.enter_context(lab.service(root))
        ask, meta, _, _, log = ctx
        ids = ask("shelf", op="rs_init", prices=prior)
        meta["rs_ids"] = ids
        ctx = (ask, meta | {"ids": ids}, *ctx[2:])

        def update(floor, patch=None, fee=False):
            return ask("shelf", op="rs_set", floor=floor, patch=patch or {}, fee=fee)

        def control():
            return {
                k: lab.run_one(ctx, "one", k, ZONE, 0)
                for k in (SKUS if not smoke else [SKUS[0], LAST])
            }

        print("Boot", mode, file=sys.stderr, flush=True)
        books = meta["books"] = {}
        books["old"] = update(100000)
        books["before"] = update(
            100000, {k: v for k, v in prices.items() if v != prior[k]}
        )
        meta["paid"] = control()
        books["now"] = update(95000)
        meta["free"] = control()
        need(
            meta["paid"][LAST]["bill"]["total"] == 102000
            and meta["free"][LAST]["bill"]["total"] == 98000
        )
        screen = stack.enter_context(nd.desktop())
        meta["images"] = calibrate(screen)
        meta["templates"] = screen.templates
        sockets = []
        for _ in SKUS:
            pair = socket.socketpair(type=socket.SOCK_DGRAM)
            for s in pair:
                stack.callback(s.close)
                s.settimeout(3)
            sockets.append(pair)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=2))
        schedule = SCHEDULE[::-1] if rep else SCHEDULE
        if smoke:
            schedule = [
                ("drift", "html", "gap"),
                ("clean", "json", "wake"),
                ("fee", "json", "patch"),
            ]
        meta["trials"] = []
        fee = False
        meta["edits"] = []
        for key in schedule:
            if fee != (key[0] == "fee"):
                fee = not fee
                meta["edits"].append(update(95000, fee=fee))
            meta["trials"].append(trial(ctx, screen, sockets, pool, books, caps, *key))
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
    return meta


def main(mode):
    need(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and HERE == Path("/lab/optional")
    )
    need(mode in ("first", "repeat", "smoke"))
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    shelf = lab.SHELF.read_text()
    anchor = "if ($input['op']==='close')"
    ext = (HERE / "catch_renew_rateshift.php").read_text().removeprefix("<?php")
    edge = lab.EDGE.read_text()
    guard = "/^OW-[A-H]$/D"
    method = "$s[0]['method_id']==='flat_rate'"
    need(
        src.count(tag)
        == shelf.count(anchor)
        == edge.count(guard)
        == shelf.count(method)
        == 1
    )
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(lab, "EDGE", Path(tmp) / "edge.php"),
        patch.object(lab, "SHELF", Path(tmp) / "shelf.php"),
    ):
        lab.EDGE.write_text(edge.replace(guard, "/^RS-[0-9]{3}$/D"))
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        lab.SHELF.write_text(
            shelf.replace(anchor, ext + anchor).replace(
                method,
                "in_array($s[0]['method_id'],['flat_rate','free_shipping'],true)",
            )
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        meta = study(root, mode)
    print(wire(meta).decode())


if __name__ == "__main__":
    main(sys.argv[1])

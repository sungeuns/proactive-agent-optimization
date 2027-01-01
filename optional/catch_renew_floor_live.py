"""Pre-connected local watchers. A separate, freshly emptied cart per served request."""

import base64
import copy
import json
import os
import queue
import random
import re
import socket
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_crossing_woo_live as lab
from . import native_display as nd
from .catch_renew_crossing_woo_live import need, runtime, shop

N, PROBE, UNIT, MS = 2000, 1000, 95000, 1_000_000
SKU, ZONE = "OW-A", "63122"
HERE = Path(__file__).parent
REQUEST = b'{"sku":"OW-A","zone":"63122"}'


def wire(obj):
    return json.dumps(obj, separators=(",", ":")).encode()


def sleep_until(at):
    delay = at - time.time_ns()
    if delay > 0:
        time.sleep(delay / 1e9)


def schedule(rep, mode):
    if mode == "smoke":
        return [("rare", "html", "floor"), ("edit", "ld", "refresh")]
    scenes = (
        ["rare", "medium", "dense", "burst", "stale", "fee", "off"]
        if not rep
        else ["rare"]
    )
    rows = [
        (s, f, a)
        for s in scenes
        for f in ("html", "ld")
        for a in ("unit", "later", "floor")
    ]
    rows += [
        ("edit", f, a) for f in ("html", "ld") for a in ("pending", "drop", "refresh")
    ]
    return rows[::-1] if rep else rows


def profile(scene, rep):
    rng = random.Random(20261230 + rep)
    order = list(range(N))
    order.remove(PROBE)
    rng.shuffle(order)
    take = {"medium": 200, "dense": N}.get(scene, 20)
    caps = [UNIT + rng.randrange(4000) for _ in range(N)]
    for i in [PROBE] + order[: take - 1]:
        caps[i] = 99000
    if scene == "edit":
        for i in order[19:39]:
            caps[i] = 99001
    return caps


def publish(row, fmt, rate):
    if fmt == "html":
        until = row["offer"]["offers"][0]["validThrough"]
        tail = "" if rate is None else f"<p>KR {ZONE} 배송비 {rate:,}원</p>"
        return (
            row["html"] + f'<time datetime="{until}">{until}</time>' + tail
        ).encode()
    data = copy.deepcopy(row["offer"])
    if rate is not None:
        for item in data["offers"][0]["shippingDetails"]:
            if item["shippingDestination"][0]["postalCode"] == [ZONE]:
                item["shippingRate"] = {
                    "@type": "MonetaryAmount",
                    "currency": "KRW",
                    "value": rate,
                }
    return wire(data)


def parse(packet, fmt):
    if fmt == "html":
        text = packet.decode()
        unit = int(
            re.search(r"Current price is: &#8361;([0-9,]+)\.", text)[1].replace(",", "")
        )
        expiry = re.search(r'<time datetime="([^"]+)">\1</time>', text)[1]
        m = re.search(r"<p>KR 63122 배송비 ([0-9,]+)원</p>", text)
        rate = int(m[1].replace(",", "")) if m else None
    else:
        data = json.loads(packet)
        (offer,) = data["offers"]
        need(data["sku"] == SKU and offer["priceCurrency"] == "KRW")
        unit, expiry = int(offer["price"]), offer["validThrough"]
        (region,) = [
            x
            for x in offer["shippingDetails"]
            if x["shippingDestination"]
            == [
                {"@type": "DefinedRegion", "addressCountry": "KR", "postalCode": [ZONE]}
            ]
        ]
        price = region.get("shippingRate")
        if price:
            need(price["currency"] == "KRW")
        rate = price["value"] if price else None
    return unit, rate, int(datetime.fromisoformat(expiry).timestamp())


def calibrate(desktop):
    blank = desktop.stable()
    desktop.templates = {blank: "blank"}
    images = {}

    def keep(label):
        images[label] = base64.b64encode(zlib.compress(desktop.pixels())).decode()

    keep("blank")
    for label in ("99000", "99001"):
        nd.PANEL[label] = ("OfferWatch   /   OW-A", f"배송비 포함 {int(label):,}원")
        hint = desktop.send(label)
        thumb = desktop.stable(blank)
        need(thumb not in desktop.templates)
        desktop.templates[thumb] = label
        keep(label)
        desktop.close(hint)
        need(desktop.stable() == blank)
    return images


def configuration(rate, scene):
    return {
        "prices": dict.fromkeys(shop.SKUS, UNIT),
        "rates": {"04524": 4000, ZONE: rate},
        "reserve": None,
        "out": None,
        "extra": SKU if scene == "fee" else "",
    }


def trial(ctx, pairs, screen, pool, rep, scene, fmt, arm):
    ask = ctx[0]
    edit = scene == "edit"
    initial = 4001 if edit else 4000
    caps = profile(scene, rep)
    slate = ask("shelf", op="timed", ends={SKU: 3}, **configuration(initial, scene))
    row = slate["catalog"][SKU]
    start = slate["base"] * 1000 * MS
    deadline = row["until"] * MS
    need(deadline == start + 3000 * MS)

    def now():
        return time.time_ns() - start

    board = publish(
        row, fmt, None if arm == "unit" else (4001 if scene == "stale" else initial)
    )
    public = ask("shelf", op="public")
    check = lab.run_one(ctx, "one", SKU, ZONE, 0)
    need(public["rates"][ZONE] == initial and check["bill"]["shipping"] == initial)
    waiting = queue.Queue()
    requests = []
    decisions = []
    work = []
    frames = []
    issued = []
    revoked = {}
    next_board = None
    change = None

    def offer(i, version):
        server, client = pairs[i]
        client.send(REQUEST)
        need(server.recv(256) == REQUEST)
        requests.append([i, version, now()])
        waiting.put((i, version))

    def broadcast(packet, version):
        delayed = []
        for i, (server, client) in enumerate(pairs):
            due = 0 if scene == "burst" else (i // 5) * MS
            if version == 1:
                sleep_until(start + due)
            server.send(packet)
            unit, rate, until = parse(client.recv(8192), fmt)
            need(until * 1000 * MS == deadline and unit == UNIT)
            t = now()
            defer = rate is not None and caps[i] < unit + rate
            decisions.append([i, version, t, rate])
            if not defer:
                offer(i, version)
            elif arm == "later":
                delayed.append((i, due + 450 * MS))
        for i, due in delayed:
            sleep_until(start + due)
            offer(i, version)

    def consume():
        nonlocal next_board, change
        sent = pool.submit(broadcast, board, 1)
        while now() < 1600 * MS:
            try:
                i, v = waiting.get(timeout=0.003)
            except queue.Empty:
                if sent.done() and waiting.empty():
                    break
                continue
            begin = now()
            if begin >= 1600 * MS:
                break
            reply = lab.run_one(ctx, "one", SKU, ZONE, 0)
            end = now()
            if scene == "off":
                revoked[i] = now()
            if edit and not work:
                sent.result()
                sleep_until(start + 420 * MS)
                change = ask("shelf", op="change", **configuration(4000, scene))
                next_board = publish(row, fmt, 4000)
                if arm != "pending":
                    while not waiting.empty():
                        waiting.get_nowait()
                    if arm == "refresh":
                        sent = pool.submit(broadcast, next_board, 2)
            server, client = pairs[i]
            server.send(wire(reply["bill"]))
            bill = json.loads(client.recv(2048))
            received = now()
            fresh = not (edit and not work)
            live = i not in revoked
            ok = (
                fresh
                and live
                and received < 1600 * MS
                and bill["status"] == 201
                and bill["total"] <= caps[i]
            )
            work.append([i, v, begin, end, received, reply, ok])
            if i == PROBE and ok:
                chosen = now()
                if chosen < 1600 * MS:
                    hint = screen.send(str(bill["total"]), 1170)
                    issued.append([chosen, now(), hint])
        sent.result()

    need(now() < 0 and screen.state() == "blank")
    sleep_until(start)
    consumer = pool.submit(consume)
    for j in range(155):
        sleep_until(start + j * 20 * MS)
        frames.append([now(), screen.state()])
    consumer.result()
    after = lab.run_one(ctx, "one", SKU, ZONE, 0)
    need(
        screen.stable() == next(k for k, v in screen.templates.items() if v == "blank")
    )
    print(
        rep,
        scene,
        fmt,
        arm,
        len(requests),
        len(work),
        sum(r[-1] for r in work),
        len(issued),
        file=sys.stderr,
        flush=True,
    )
    return {
        "scene": scene,
        "fmt": fmt,
        "arm": arm,
        "slate": slate,
        "public": public,
        "check": check,
        "after": after,
        "change": change,
        "boards": [p.decode() for p in (board, next_board) if p],
        "decisions": decisions,
        "requests": requests,
        "work": work,
        "frames": frames,
        "issued": issued,
        "revoked": list(revoked.items()),
    }


def study(root, rep, mode):
    with ExitStack() as stack:
        ctx = stack.enter_context(lab.service(root))
        _, meta, _, _, metrics = ctx
        screen = stack.enter_context(nd.desktop())
        meta["images"] = calibrate(screen)
        meta["templates"] = screen.templates
        sockets = []
        for _ in range(N):
            pair = socket.socketpair(type=socket.SOCK_DGRAM)
            for s in pair:
                stack.callback(s.close)
                s.settimeout(2)
            sockets.append(pair)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=2))
        meta["runs"] = [
            trial(ctx, sockets, screen, pool, rep, *key) for key in schedule(rep, mode)
        ]
        meta["metrics"] = [json.loads(x) for x in metrics.read_text().splitlines()]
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
    qty = "$p->set_stock_quantity((int)$available);"
    extension = (HERE / "catch_renew_dispatch.php").read_text().removeprefix("<?php")
    need(src.count(tag) == shelf.count(anchor) == shelf.count(qty) == 1)
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(anchor, extension + anchor).replace(
                qty, "$p->set_stock_quantity($sku==='OW-A'?2000:(int)$available);"
            )
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        meta = study(root, int(mode == "repeat"), mode)
    print(wire(meta).decode())


if __name__ == "__main__":
    main(sys.argv[1])

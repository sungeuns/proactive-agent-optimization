"""Run in bwrap only. Four independent cohorts on Unix datagram pairs."""

import base64
import copy
import hashlib
import json
import os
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

from tools.offerwatch_renew_relaycart import Merchant, Release, amount, decide

from . import catch_renew_floor_live as base
from .catch_renew_floor_live import (
    HERE,
    MS,
    SKU,
    ZONE,
    lab,
    nd,
    need,
    runtime,
    shop,
    sleep_until,
    wire,
)

N = 2048
SCOPE = ("lab", SKU, "KR", ZONE, "KRW", "guest", 1)
FIELD = "https://offerwatch.invalid/guest-summary"
STEPS = {
    "stable": ("private", "fresh", "full", "last"),
    "delivery": ("first", "shipping", "full"),
    "drop": ("first", "shipping", "full"),
    "fee": ("fresh", "first", "shipping", "full", "last"),
    "late": ("fresh", "full", "last"),
    "revoke": ("last",),
}
SCHEDULE = [
    (s, f, a) for s, arms in STEPS.items() for f in ("html", "ld") for a in arms
]


def state(scene, k):
    rate = int((scene == "delivery" and k in (1, 2)) or (scene == "drop" and k < 2))
    return [4000 + rate, int(scene == "fee" and k >= 2)]


def page(x, fmt, arm):
    until = x["offer"]["offers"][0]["validThrough"]
    marked = arm in ("full", "last")
    if fmt == "html":
        extra = f"<p>KR 63122 배송비 {x['charge']:,}원</p>" if arm == "shipping" else ""
        if marked:
            extra = f'<meta name="guest-summary" content="{x["tag"]}">'
        return (x["html"] + f'<time datetime="{until}">{until}</time>' + extra).encode()
    data = copy.deepcopy(x["offer"])
    if arm == "shipping":
        (slot,) = [
            s
            for s in data["offers"][0]["shippingDetails"]
            if s["shippingDestination"][0]["postalCode"] == ["63122"]
        ]
        slot["shippingRate"] = {
            "@type": "MonetaryAmount",
            "currency": "KRW",
            "value": x["charge"],
        }
    if marked:
        data[FIELD] = x["tag"]
    return wire(data)


def parse(raw, fmt, arm):
    if fmt == "html":
        text = raw.decode()
        need("Demo A" in text)
        unit = int(
            re.search(r"Current price is: &#8361;([0-9,]+)\.", text)[1].replace(",", "")
        )
        expires = re.search(r'<time datetime="([^"]+)">\1</time>', text)[1]
        if arm in ("full", "last"):
            tag = re.search(r'name="guest-summary" content="([a-f0-9]{24})"', text)[1]
        elif arm == "shipping":
            tag = re.search(r"KR 63122 배송비 ([0-9,]+)원", text)[1]
        else:
            tag = None
    else:
        data = json.loads(raw)
        (offer,) = data["offers"]
        need(data["sku"] == SKU and offer["priceCurrency"] == "KRW")
        unit = int(offer["price"])
        expires = offer["validThrough"]
        if arm in ("full", "last"):
            tag = data[FIELD]
        elif arm == "shipping":
            (slot,) = [
                s
                for s in offer["shippingDetails"]
                if s["shippingDestination"][0]["postalCode"] == ["63122"]
            ]
            tag = format(slot["shippingRate"]["value"], ",")
        else:
            tag = None
    return unit, int(datetime.fromisoformat(expires).timestamp()) * 1000, tag


def record(times):
    # Keep the actual per-recipient order and delivery times (in microseconds).
    return base64.b64encode(
        zlib.compress(b"".join(int(t // 1000).to_bytes(4, "big") for t in times))
    ).decode()


def trial(ctx, pairs, screen, pool, rep, scene, fmt, arm):
    ask = ctx[0]
    plan = base.configuration(state(scene, 0)[0], "stable")
    slate = ask("shelf", op="timed", ends={SKU: 5}, **plan)
    start = slate["base"] * 1000 * MS
    due = slate["catalog"][SKU]["until"]
    need(due * MS == start + 5000 * MS)

    def now():
        return time.time_ns() - start

    def stamp():
        return time.time_ns() // MS

    def quote():
        t = now()
        result = lab.run_one(ctx, "one", SKU, ZONE, 0)
        return [t, now(), result]

    def snapshot(change):
        t = now()
        x = ask("shelf", op="bulletin", set=change)
        return [t, now(), x]

    def descriptor(sn):
        x = sn[2]
        return Release(SCOPE, x["unit"], x["until"], x["tag"])

    groups = []
    issued = []
    frames = []
    work = []
    member = Merchant()
    before = quote()

    def receive(i, sum_, opening, released, live):
        seller, client = pairs[i]
        seller.send(wire([opening[0], opening[1], released, sum_]))
        unit, until, key, got = json.loads(client.recv(512))
        need(unit == 95000 and until == due and got == sum_ and key == released)
        at = now()
        status = decide(
            Release(SCOPE, unit, until, key if arm in ("full", "last") else "0" * 24),
            got,
            (start + at) // MS,
            99000,
            allowed=live,
            seen=False,
        )
        if i == 4 * N - 1 and status == "candidate":
            t = now()
            if t < 3600 * MS:
                hint = screen.send(str(got), 1170)
                issued.append([t, now(), hint])
        return at, status

    def admit(k):
        sleep_until(start + 650 * k * MS)
        read = snapshot(state(scene, k))
        packet = page(read[2], fmt, arm)
        digest = hashlib.sha256(packet).hexdigest()
        parsed = parse(packet, fmt, arm)
        need(parsed[:2] == (95000, due))
        requests = []
        for i in range(k * N, (k + 1) * N):
            seller, client = pairs[i]
            seller.send(packet)
            need(parse(client.recv(8192), fmt, arm) == parsed)
            client.send(base.REQUEST)
            need(seller.recv(256) == base.REQUEST)
            requests.append(now())
        groups.append(
            {
                "read": read,
                "digest": digest,
                "bytes": len(packet),
                "parsed": parsed,
                "requests": record(requests),
                "sealed": now(),
            }
        )
        return parsed

    def private():
        parsed = admit(0)

        def later():
            for k in (1, 2, 3):
                admit(k)

        rest = pool.submit(later)
        for i in range(N):
            if now() >= 3600 * MS:
                break
            q = quote()
            at, status = receive(i, q[2]["bill"]["total"], parsed, None, True)
            work.append([q, at, status])
        rest.result()
        need(len(work) < N)

    def grouped():
        prev = None
        total = None
        for k in range(4):
            parsed = admit(k)
            r = groups[k]
            r.update(carts=[], refresh=[], edit=None)

            def cart(r=r):
                q = quote()
                r["carts"].append(q)
                return q[2]["bill"]

            def change(r=r, k=k):
                if scene == "late" and k == 3 and not r["edit"]:
                    r["edit"] = snapshot([4000, 1])

            def refresh(r=r, change=change):
                change()
                trace = []
                t = now()
                code, marker = lab.request(
                    ctx[2], ctx[3], {}, trace, 0, "lab-quote", {"check": "OW-A"}
                )
                x = [t, now(), marker, trace]
                need(code == 200)
                r["refresh"].append(x)
                return descriptor(x)

            released = parsed[2]
            if arm == "last":
                result = member.bulletin(Release(SCOPE, *parsed), cart, refresh, stamp)
                total = None if result is None else result[1]
                if result:
                    released = result[0].marker
            else:
                if arm == "fresh" or prev != parsed:
                    total = amount(parsed[0], cart())
                change()
            prev = parsed
            r["revoked"] = now() if scene == "revoke" and k == 3 else None
            r["released"] = released
            r["total"] = total
            replies = []
            statuses = []
            if total is not None:
                for i in range(k * N, (k + 1) * N):
                    at, status = receive(
                        i,
                        total,
                        parsed,
                        released,
                        not (r["revoked"] and i == 4 * N - 1),
                    )
                    replies.append(at)
                    statuses.append(status[0])
            r["times"] = record(replies)
            r["results"] = "".join(statuses)
            r["truth"] = quote()

    if now() >= 0 or screen.state() != "blank":
        raise RuntimeError((now(), screen.state()))
    sleep_until(start)
    worker = pool.submit(private if arm == "private" else grouped)
    for j in range(255):
        sleep_until(start + 20 * j * MS)
        frames.append([now(), screen.state()])
    worker.result()
    need(
        screen.stable() == next(k for k, v in screen.templates.items() if v == "blank")
    )
    print(
        rep,
        scene,
        fmt,
        arm,
        len(work) + sum(len(x.get("carts", [])) for x in groups),
        sum(x.get("results", "").count("c") for x in groups),
        len(issued),
        round(groups[-1]["sealed"] / MS),
        file=sys.stderr,
        flush=True,
    )
    return {
        "scene": scene,
        "fmt": fmt,
        "arm": arm,
        "slate": slate,
        "before": before,
        "work": work,
        "groups": groups,
        "frames": frames,
        "issued": issued,
    }


def study(root, rep, mode):
    with ExitStack() as stack:
        ctx = stack.enter_context(lab.service(root))
        _, meta, _, _, metrics = ctx
        meta["warm"] = lab.run_one(ctx, "one", SKU, ZONE, 0)
        screen = stack.enter_context(nd.desktop())
        meta["images"] = base.calibrate(screen)
        meta["templates"] = screen.templates
        sockets = []
        for _ in range(4 * N):
            pair = socket.socketpair(type=socket.SOCK_DGRAM)
            for s in pair:
                stack.callback(s.close)
                s.settimeout(2)
            sockets.append(pair)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=2))
        schedule = SCHEDULE[::-1] if rep else SCHEDULE
        if mode == "smoke":
            schedule = [("late", "ld", "last"), ("stable", "html", "private")]
        meta["runs"] = [
            trial(ctx, sockets, screen, pool, rep, *key) for key in schedule
        ]
        meta["metrics"] = [json.loads(x) for x in metrics.read_text().splitlines()]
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
    qty = "$p->set_stock_quantity((int)$available);"
    ext = "".join(
        (HERE / ("catch_renew_" + n + ".php")).read_text().removeprefix("<?php")
        for n in ("dispatch", "relaycart")
    )
    need(src.count(tag) == shelf.count(anchor) == shelf.count(qty) == 1)
    # Short read-only validation path inside the same private HTTP server.
    edge = lab.EDGE.read_text()
    guard = "    shelf_need(array_keys($input)"
    need(edge.count(guard) == 1)
    a = ext.index("    $id=get_option('shelf_ids')['OW-A'];")
    b = ext.index("    ob_start();", a)
    verify = (
        """    if ($input===['check'=>'OW-A']) {
        $before=shelf_now();
        $key=get_option('shelf_rates')['63122'];
"""
        + ext[a:b]
        + """
        $after=shelf_now();
        header('Content-Type: application/json');
        echo wp_json_encode(compact('before','after','stock','unit','charge','fee','until','tag'));
        exit;
    }
"""
    )
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(lab, "EDGE", Path(tmp) / "edge.php"),
    ):
        lab.EDGE.write_text(edge.replace(guard, verify + guard))
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(anchor, ext + anchor).replace(
                qty, "$p->set_stock_quantity($sku==='OW-A'?8192:(int)$available);"
            )
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        meta = study(root, int(mode == "repeat"), mode)
    print(wire(meta).decode())


if __name__ == "__main__":
    main(sys.argv[1])

"""Two independent, temporary Woo stores and a fixed local MCP bridge."""

import copy
import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_crossing_woo_live as http
from . import native_display as nd
from .catch_renew_crossing_woo_live import need, runtime, shop
from .catch_renew_rival_live import calibrate
from .catch_renew_roundtrip_live import compact, path, rows, save, tick, worker

SKUS = ["OW-A", "OW-B"]
LANES = [
    (f, p, 0)
    for f in ("html", "json")
    for p in ("unit", "remember", "incumbent", "challenger", "both")
]
HERE = Path(__file__).parent
PLANS = tuple(f"{i}{a}{b}" for i in range(5) for a in range(2) for b in range(2))
CONTROL = ("off", "mismatch", "region", "late", "stale", "mapper")


def config(case, reverse):
    idx, a, b = map(
        int,
        case
        if case in PLANS
        else (
            "211" if case in ("off", "mismatch", "region", "late", "stale") else "201"
        ),
    )
    initial = [(96000, 4000), (96500, 4500)]
    units = [95000 + idx * 500, 97000 - idx * 500]
    current = [(p, 100000 - k * 1000 - p) for p, k in zip(units, (a, b), strict=True)]
    return (initial[::-1], current[::-1]) if reverse else (initial, current)


def page(fmt, policy, rev, views, case, reverse):
    parts = []
    for j, v in enumerate(views):
        inc = j == int(reverse)
        show = policy in ("both", "incumbent" if inc else "challenger")
        amount = 4 if case == "mapper" and inc else v["rate"]
        if fmt == "html":
            until = v["offer"]["offers"][0]["validThrough"]
            tail = f"<p>KR 04524 배송비 {amount:,}원</p>" if show else ""
            parts.append(v["html"] + f'<time datetime="{until}">{until}</time>' + tail)
        else:
            doc = copy.deepcopy(v["marked"] if show else v["offer"])
            if show and case == "mapper" and inc:
                for d in doc["offers"][0]["shippingDetails"]:
                    if "shippingRate" in d:
                        d["shippingRate"]["value"] = amount
            parts.append(doc)
    return {
        "meta": {"rev": rev},
        "raw": "<!--store-->".join(parts) if fmt == "html" else compact(parts),
        "mime": "text/html" if fmt == "html" else "application/ld+json",
    }


def wait(at):
    if (left := at - tick()) > 0:
        time.sleep(left / 1000)


def episode(stores, screens, pool, proc, case, rev, reverse):
    initial, current = config(case, reverse)

    def change(j, table, until=None):
        unit, shipping = table[j]
        return stores[j][0](
            "shelf",
            op="outbid",
            sku=SKUS[j],
            price=unit,
            rate=shipping,
            until=until or int(time.time()) + 180,
            view=until is not None,
        )

    def cart(j):
        before = tick()
        x = http.run_one(stores[j], "one", SKUS[j], "04524", 0)
        return {"start": before, "end": tick(), "data": x}

    def pair(fn, *args):
        jobs = [pool.submit(fn, j, *args) for j in range(2)]
        return [a.result() for a in jobs]

    enrollment = pair(change, initial)
    opening = pair(cart)
    after = tick()
    opened = [{k: c["data"]["bill"][k] for k in ("unit", "shipping")} for c in opening]
    for i in range(len(LANES)):
        save(
            path(i, "consent"),
            {
                "rev": rev,
                "allowed": True,
                "seen": False,
                "after": after,
                "open": opened,
            },
        )
    until = int(time.time()) + 5
    views = pair(change, current, until)
    edited = None
    if case == "stale":
        current[0] = (current[0][0], 5000)
        edited = change(0, current, until)
    truth = pair(cart)
    finish = tick()
    pages = [page(f, p, rev, views, case, reverse) for f, p, _ in LANES]
    clock = tick()
    deadline = until * 1000
    need(clock + 3000 < deadline)
    sent = []
    for i, doc in enumerate(pages):
        sent.append(tick())
        save(path(i, "page"), doc)

    def queried(j, order):
        return {i: cart(j) for i in order if requests[i]["sku"] == SKUS[j]}

    frames = [[] for _ in LANES]
    responses = [None] * len(LANES)
    revoked = None
    release = clock + 220
    order = list(range(len(LANES)))
    offset = rev % len(order)
    order = order[offset:] + order[:offset]
    if reverse:
        order.reverse()
    pending = None
    for goal in range(clock, deadline + 220, 20):
        wait(goal)
        need(proc.poll() is None)
        for s, trace in zip(screens, frames, strict=True):
            trace.append([tick(), s.state()])
        if pending is None and tick() >= release:
            requests = [
                json.loads(path(i, "request" + str(rev)).read_bytes())
                for i in range(len(LANES))
            ]
            pending = [pool.submit(queried, j, order) for j in range(2)]
            if case == "off":
                for i in order:
                    file = path(i, "consent")
                    save(file, {**json.loads(file.read_bytes()), "allowed": False})
                revoked = tick()
        if (
            pending
            and all(t.done() for t in pending)
            and (case != "late" or tick() >= deadline - 1200)
        ):
            work = [t.result() for t in pending]
            for i in order:
                j = SKUS.index(requests[i]["sku"])
                q = {
                    "shop": "AB"[j],
                    "sku": SKUS[j],
                    "zone": "04524",
                    "currency": "KRW",
                    "quantity": 1,
                    "until": deadline,
                    "rev": rev,
                    **work[j][i]["data"]["bill"],
                }
                if case == "mismatch":
                    q["sku"] = SKUS[1 - j]
                if case == "region":
                    q["zone"] = "63122"
                responses[i] = {"ts": tick(), "quote": q}
                save(path(i, "reply" + str(rev)), q)
            pending = []
    need(pending == [])
    reports = [rows(path(i, "record"))[rev] for i in range(len(LANES))]
    print(rev, case, [r["status"] for r in reports], file=sys.stderr, flush=True)
    return {
        "case": case,
        "enrollment": enrollment,
        "opening": opening,
        "after": after,
        "truth": truth,
        "edited": edited,
        "views": views,
        "finish": finish,
        "clock": clock,
        "sent": sent,
        "until": deadline,
        "requests": requests,
        "order": order,
        "work": [[x[i] for i in order if i in x] for x in work],
        "revoked": revoked,
        "responses": responses,
        "reports": reports,
        "frames": frames,
    }


def run(root, mode):
    cases = (
        PLANS + CONTROL
        if mode == "first"
        else PLANS[::-1]
        if mode == "repeat"
        else ("201", "410")
    )
    with ExitStack() as stack:
        stores = [stack.enter_context(http.service(root)) for _ in range(2)]
        need(stores[0][2] != stores[1][2] and stores[0][4] != stores[1][4])
        screens = [stack.enter_context(nd.desktop()) for _ in LANES]
        images = calibrate(screens)
        save(
            Path("/tmp/lanes"),
            [
                {"bus": s.env["DBUS_SESSION_BUS_ADDRESS"], "format": f, "policy": p}
                for s, (f, p, _) in zip(screens, LANES, strict=True)
            ],
        )
        for i, (fmt, _, _) in enumerate(LANES):
            save(
                path(i, "page"),
                {
                    "meta": {"rev": 0},
                    "raw": "",
                    "mime": "text/html" if fmt == "html" else "application/ld+json",
                },
            )
            for k in ("activity", "record"):
                path(i, k).write_text("")
        with worker() as (proc, versions), ThreadPoolExecutor(max_workers=4) as pool:
            events = [
                episode(stores, screens, pool, proc, case, i, mode == "repeat")
                for i, case in enumerate(cases, 1)
            ]
        sessions = [
            {"activity": rows(path(i, "activity")), "start": rows(path(i, "record"))[0]}
            for i in range(len(LANES))
        ]
        shops = []
        for _, meta, _, _, log in stores:
            meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
            shops.append(meta)
    return {
        "shops": shops,
        "environment": versions,
        "images": images,
        "templates": screens[0].templates,
        "events": events,
        "sessions": sessions,
    }


def main(mode):
    need(
        mode in ("first", "repeat", "probe")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and Path.cwd() == Path("/lab")
    )
    os.umask(0o077)
    root = runtime.HERE
    tag = "if ($role==='store_return')"
    hook = "if ($input['op']==='close')"
    source = (root / "bootstrap.php").read_text()
    shelf = http.SHELF.read_text()
    need(source.count(tag) == shelf.count(hook) == 1)
    ext = (HERE / "catch_renew_outbid.php").read_text().removeprefix("<?php")
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(
            source.replace(tag, shop.HOOK + tag)
        )
        (runtime.HERE / "shelf.php").write_text(shelf.replace(hook, ext + hook))
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        result = run(root, mode)
    print(compact(result))


if __name__ == "__main__":
    main(sys.argv[1])

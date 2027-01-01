"""Two independent, temporary Woo stores and a fixed local MCP bridge."""

import base64
import copy
import json
import os
import socket
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_crossing_woo_live as http
from . import native_display as nd
from .catch_renew_crossing_woo_live import need, runtime, shop
from .catch_renew_roundtrip_live import compact, path, rows, save, tick, worker

PLANS = (
    "AABB",
    "ABAB",
    "ABBA",
    "BAAB",
    "BABA",
    "BBAA",
    "ABABAABB",
    "BABABBAA",
    "AABBAABB",
    "BBAABBAA",
    "AABBABBA",
    "BBAABAAB",
)
CONTROL = ("off", "mismatch", "fee", "partial", "late")
SKUS = ["OW-A", "OW-B"]
LANES = [
    (f, p, 100000) for f in ("html", "json") for p in ("current", "peak", "last", "all")
] + [("json", "all", 99000), ("json", "all", 101000)]
HERE = Path(__file__).parent


def fingerprint(screen):
    return base64.b64encode(zlib.compress(screen.pixels())).decode()


def calibrate(screens):
    blank = screens[0].stable()
    images = {"blank": fingerprint(screens[0])}
    for s in screens:
        need(s.snapshot() == blank)
        s.templates = {blank: "blank"}
    for name in "AB":
        for amount in (99000, 100000):
            tag = f"{name}{amount}"
            nd.PANEL[tag] = (f"OfferWatch   /   {name}", f"배송비 포함 {amount:,}원")
            hints = [s.send(tag) for s in screens]
            for s in screens:
                h = s.stable(blank)
                need(h not in s.templates)
                s.templates[h] = tag
                need(s.templates == screens[0].templates)
            images[tag] = fingerprint(screens[0])
            for s, hint in zip(screens, hints, strict=True):
                s.close(hint)
                need(s.stable() == blank)
    return images


def page(fmt, policy, rev, views, panels, control):
    parts = []
    for j, (view, series) in enumerate(zip(views, panels, strict=True)):
        peak = max(x[2] for x in series) if policy == "peak" else 0
        periods = (
            series if policy == "all" else series[-2:-1] if policy == "last" else []
        )
        if j and control == "partial":
            peak, periods = 0, []
        if fmt == "html":
            until = view["offer"]["offers"][0]["validThrough"]
            table = "".join(
                "<tr>" + "".join(f"<td>{n}</td>" for n in fields) + "</tr>"
                for fields in [[j + 1, 4000, peak, rev], *periods]
            )
            parts.append(
                view["html"]
                + f'<time datetime="{until}">{until}</time><table data-ow="periods"><tbody>{table}</tbody></table>'
            )
        else:
            product = copy.deepcopy(view["offer"])
            product["https://offerwatch.invalid/periods"] = {
                "@type": "@json",
                "@value": ["AB"[j], 4000, peak, rev, *periods],
            }
            parts.append(product)
    return {
        "meta": {"rev": rev},
        "raw": "<!--store-->".join(parts) if fmt == "html" else compact(parts),
        "mime": "text/html" if fmt == "html" else "application/ld+json",
    }


def wait(at):
    if (left := at - tick()) > 0:
        time.sleep(left / 1000)


def episode(stores, screens, pool, proc, case, rev, reverse):
    normal = list(reversed([95000, 96000])) if reverse else [95000, 96000]
    prices = normal.copy()

    def change(j, until=None):
        return stores[j][0](
            "shelf",
            op="rival",
            sku=SKUS[j],
            price=prices[j],
            until=until or int(time.time()) + 120,
            view=until is not None,
        )

    def cart(j):
        before = tick()
        x = http.run_one(stores[j], "one", SKUS[j], "04524", 0)
        return {"start": before, "end": tick(), "data": x}

    def pair(fn, *args):
        jobs = [pool.submit(fn, j, *args) for j in range(2)]
        return [a.result() for a in jobs]

    enrollment = pair(change)
    opening = pair(cart)
    after = tick()
    for i, (_, _, cap) in enumerate(LANES):
        save(
            path(i, "consent"),
            {"rev": rev, "after": after, "cap": cap, "allowed": True, "seen": False},
        )
    starts = [after, after]
    panels = [[], []]
    moves = []
    for key in case if case in PLANS else "ABAB":
        j = "AB".index(key)
        previous = prices[j]
        prices[j] = 97000 if previous != 97000 else normal[j]
        event = change(j)
        panels[j].append([starts[j], event["before"], previous + 4000])
        starts[j] = event["after"]
        witness = pair(cart)
        moves.append({"write": event, "check": witness})
        wait(event["after"] + 130)
    until = int(time.time()) + 4
    views = pair(change, until)
    finish = tick()
    for j in range(2):
        panels[j].append([starts[j], finish, prices[j] + 4000])
    pages = [page(f, p, rev, views, panels, case) for f, p, _ in LANES]
    clock = tick()
    deadline = until * 1000
    need(clock + 2400 < deadline)
    sent = []
    for i, doc in enumerate(pages):
        save(path(i, "page"), doc)
        sent.append(tick())

    def queried(j, order):
        result = {}
        for i in order:
            result[i] = cart(j)
        return result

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
                quotes = []
                for j in range(2):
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
                    if j == 0 and case == "mismatch":
                        q["sku"] = "OW-B"
                    if j == 0 and case == "fee":
                        q["fee"] += 1
                        q["total"] += 1
                    quotes.append(q)
                responses[i] = {"ts": tick(), "quotes": quotes}
                save(path(i, "reply" + str(rev)), quotes)
            pending = []
    need(pending == [])
    reports = [rows(path(i, "record"))[rev] for i in range(len(LANES))]
    print(rev, case, [r["status"] for r in reports], file=sys.stderr, flush=True)
    return {
        "case": case,
        "enrollment": enrollment,
        "opening": opening,
        "after": after,
        "moves": moves,
        "views": views,
        "finish": finish,
        "clock": clock,
        "sent": sent,
        "until": deadline,
        "requests": requests,
        "order": order,
        "work": [[x[i] for i in order] for x in work],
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
        else ("ABAB", "AABB")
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
    ext = (HERE / "catch_renew_rival.php").read_text().removeprefix("<?php")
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

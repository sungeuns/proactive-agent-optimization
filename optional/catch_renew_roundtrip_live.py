"""Inside bwrap only. Each MCP price reader has a separate desktop and cart."""

import base64
import json
import os
import socket
import subprocess
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path

from . import catch_renew_chain_woo_live as woo
from . import native_display as nd
from .catch_renew_chain_woo_live import need

DUE = 2600
POST = 340
ORDER = (
    "front",
    "back",
    "back",
    "front",
    "same",
    "held",
    "edit",
    "stock",
    "off",
    "late",
    "withdraw",
)
LANES = [
    (kind, fmt)
    for kind in ("early", "wait", "public", "cart")
    for fmt in ("html", "json")
]
TMP = Path("/tmp")


def tick():
    return time.time_ns() // 1000000


def compact(o):
    return json.dumps(o, separators=(",", ":"), ensure_ascii=False)


def path(i, key):
    return TMP / f"lane{i}-{key}"


def save(f, obj):
    p = f.with_suffix(".new")
    p.write_text(compact(obj))
    p.replace(f)


def rows(f):
    return [json.loads(x) for x in f.read_text().splitlines()]


def calibrate(screens):
    blank = screens[0].stable()
    for s in screens:
        need(s.snapshot() == blank)
        s.templates = {blank: "blank"}

    def image():
        return base64.b64encode(zlib.compress(screens[0].pixels())).decode()

    images = {"blank": image()}
    for price in [99000, 99001, 98000, 98001, 99000]:
        k = str(price)
        nd.PANEL[k] = ("OfferWatch   /   Mug", f"배송비 포함 {price:,}원")
        hints = [s.send(k) for s in screens]
        for s, h in zip(screens, hints, strict=True):
            val = s.stable(blank)
            need(s.templates.get(val, k) == k)
            s.templates[val] = k
            s.close(h)
        for s in screens:
            need(s.stable() == blank and s.templates == screens[0].templates)
    for k in ("99000", "99001", "98000", "98001"):
        h = screens[0].send(k)
        need(screens[0].templates[screens[0].stable(blank)] == k)
        images[k] = image()
        screens[0].close(h)
        need(screens[0].stable() == blank)
    return images


@contextmanager
def worker():
    with subprocess.Popen(
        ["/lab/node", "/lab/worker.cjs", "agent"],
        cwd="/tmp/workspace",
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as p:
        try:
            line = p.stdout.readline()
            need(bool(line))
            yield p, json.loads(line)
            p.stdin.write("end\n")
            p.stdin.flush()
            need(p.wait(timeout=15) == 0)
        finally:
            if p.poll() is None:
                p.kill()


def page(x, rev, due, previous, kind, fmt):
    meta = {**woo.SCOPE, "rev": rev, "shipping": x["shipping"], "until": due}
    if rev > 0 and kind in ("public", "cart"):
        src = previous["cart" if kind == "cart" else "listing"]
        meta["previous"] = src["total"] or None
    return {
        "meta": meta,
        "raw": x["html"] if fmt == "html" else compact(x["offer"]),
        "mime": "text/html" if fmt == "html" else "application/ld+json",
    }


def origin(shop, unit, stock=True):
    at = shop.set_price(unit, 4000, stock)
    return {"at": at, "listing": shop.read(), "cart": shop.quote()}


def observe(screens, shop, host, kind, rev):
    a = rev % 2 == 1
    high = kind not in (("back", "same") if a else ("front", "same"))
    old = origin(
        shop, 98000 if high else 96000 if a else 95000, not (a and kind == "held")
    )
    now = origin(shop, 95000 if a else 94000)
    alter = a and kind in ("stock", "edit")
    changed = None

    def update():
        at = shop.set_price(95000, 4000 + int(kind == "edit"), kind != "stock")
        return {"at": at, "cart": shop.quote()}

    start = tick()
    delay = 1650 if kind == "late" and a else 0
    sent = None
    until = start + DUE
    results = [{"frames": []} for _ in screens]
    todo = {}
    waiting = set()
    revoked = None

    def query(i):
        begin = tick()
        bill = shop.quote()
        stop = tick()
        response = {"rev": rev, **bill}
        save(path(i, "reply" + str(rev)), response)
        return {"start": begin, "bill": response, "end": stop}

    with ThreadPoolExecutor(max_workers=8) as pool:
        for goal in range(0, DUE + POST + 1, 20):
            wait = start + goal - tick()
            if wait > 0:
                time.sleep(wait / 1000)
            if sent is None and tick() >= start + delay:
                sent = tick()
                order = range(len(LANES))
                if (rev - 1) // 2 % 2:
                    order = reversed(order)
                for i in order:
                    rule, fmt = LANES[i]
                    save(
                        path(i, "consent"),
                        {
                            "rev": rev,
                            "reset": a,
                            "allowed": kind != "off" and (a or kind != "withdraw"),
                        },
                    )
                    save(
                        path(i, "page"),
                        page(now["listing"], rev, until, old, rule, fmt),
                    )
            for i, (s, r) in enumerate(zip(screens, results, strict=True)):
                r["frames"].append([tick() - start, s.state()])
                if i not in todo and i not in waiting:
                    request = path(i, "request" + str(rev))
                    if request.exists():
                        r["ask"] = json.loads(request.read_bytes())
                        waiting.add(i)
            if (alter or (a and kind == "withdraw")) and len(waiting) < 6 and not todo:
                continue
            if alter and not changed:
                changed = pool.submit(update)
            if changed and not changed.done():
                continue
            if a and kind == "withdraw" and not revoked:
                for i in range(len(LANES)):
                    save(path(i, "consent"), {"rev": rev, "reset": a, "allowed": False})
                revoked = tick()
            for i in sorted(waiting, reverse=bool((rev - 1) // 2 % 2)):
                todo[i] = pool.submit(query, i)
            waiting.clear()
            need(host.poll() is None)
        for i, f in todo.items():
            results[i]["quote"] = f.result()
    for i, r in enumerate(results):
        r["host"] = rows(path(i, "record"))[-1]
        need(r["host"]["rev"] == rev)
    print(
        kind,
        rev,
        " ".join(r["host"]["status"] for r in results),
        [r.get("quote", {}).get("end", start) - start for r in results],
        file=sys.stderr,
        flush=True,
    )
    return {
        "case": kind,
        "rev": rev,
        "old": old,
        "now": now,
        "change": changed.result() if changed else None,
        "revoked": revoked,
        "start": start,
        "sent": sent,
        "results": results,
    }


def main():
    need(
        Path.cwd() == Path("/lab")
        and not Path("/home").exists()
        and socket.if_nameindex() == [(1, "lo")]
    )
    need(
        not {"DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY"}
        & os.environ.keys()
    )
    os.umask(0o077)
    need(sys.argv[1] in ("smoke", "measure"))
    with ExitStack() as stack:
        shop = stack.enter_context(woo.setup())
        print(shop.versions, file=sys.stderr, flush=True)
        screens = [stack.enter_context(nd.desktop()) for _ in LANES]
        images = calibrate(screens)
        save(
            TMP / "lanes",
            [
                {"bus": s.env["DBUS_SESSION_BUS_ADDRESS"], "policy": k, "format": f}
                for s, (k, f) in zip(screens, LANES, strict=True)
            ],
        )
        initial = origin(shop, 96000)
        for i, (k, f) in enumerate(LANES):
            save(path(i, "consent"), {"rev": 0, "allowed": True, "reset": True})
            save(path(i, "page"), page(initial["listing"], 0, 0, None, k, f))
            for key in ("record", "activity"):
                path(i, key).write_text("")
        events = []
        with worker() as (host, versions):
            print(versions, file=sys.stderr, flush=True)
            for kind in ORDER if sys.argv[1] == "measure" else ["back"]:
                for _ in range(2):
                    events.append(observe(screens, shop, host, kind, len(events) + 1))
        logs = [
            {
                "activity": rows(path(i, "activity")),
                "enrolled": rows(path(i, "record"))[0],
            }
            for i in range(len(LANES))
        ]
        print(
            compact(
                {
                    "shop": shop.versions,
                    "initial": initial,
                    "environment": versions,
                    "lanes": LANES,
                    "events": events,
                    "logs": logs,
                    "images": images,
                    "templates": screens[0].templates,
                }
            )
        )


if __name__ == "__main__":
    main()

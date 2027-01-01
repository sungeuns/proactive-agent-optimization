"""Local CLI-only Woo + OpenClaw notifications in the dedicated network namespace."""

import base64
import json
import os
import socket
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from itertools import permutations
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_shelfstart_woo_live as shelf
from . import native_display as nd
from .catch_renew_roundtrip_live import compact, path, rows, save, tick, worker
from .catch_renew_shelfstart_woo_live import need
from .woo import runtime

HERE = Path(__file__).resolve().parent
LANES = [("html", False), ("html", True), ("json", False), ("json", True)]
SKUS = shelf.SKUS[:3]
PRICES = dict(zip(shelf.SKUS, [95000, 95500, 96000] + [96000] * 5, strict=True))
CASES = {"".join(map(str, c)): c for c in permutations((3, 5, 7))}
CASES.update(
    tie=(7, 7, 7),
    join=(7, 5, 7),
    miss=(7, 3, 7),
    fee=(3, 5, 7),
    reserved=(7, 5, 3),
    withdraw=(3, 5, 7),
)
DURATION = 7360


@contextmanager
def store():
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    raw = (HERE / "catch_renew_shelfstart_woo.php").read_text()
    marker = "if ($input['op']==='close')"
    need(src.count(tag) == raw.count(marker) == 1)
    extra = (HERE / "catch_renew_dispatch.php").read_text().removeprefix("<?php")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "bootstrap.php").write_text(src.replace(tag, shelf.HOOK + tag))
        (folder / "shelf.php").write_text(raw.replace(marker, extra + marker))
        (folder / "patch.php").write_bytes((runtime.HERE / "patch.php").read_bytes())
        with patch.object(runtime, "HERE", folder), runtime.store(bytecode=True) as ask:
            ask("shelf", op="setup")
            yield ask
            need(ask("shelf", op="close") == [0, 0, 0])


def page(renderer, series, rev, catalog, keys):
    fmt, exact = renderer
    parts = []
    for sku in keys:
        row = catalog[sku]
        expiry = row["offer"]["offers"][0]["validThrough"]
        if fmt == "html":
            fragment = row["html"]
            if exact:
                fragment += f'<time datetime="{expiry}">{expiry}</time>'
            parts.append(fragment)
        else:
            item = json.loads(compact(row["offer"]))
            if not exact:
                del item["offers"][0]["validThrough"]
            parts.append(item)
    return {
        "meta": {"rev": rev, "series": series, "keys": keys, "shipping": 4000},
        "raw": "<!--next-->".join(parts) if fmt == "html" else compact(parts),
        "mime": "text/html" if fmt == "html" else "application/ld+json",
    }


def calibrate(screens):
    def image():
        return base64.b64encode(zlib.compress(screens[0].pixels())).decode()

    blank = screens[0].stable()
    images = {"blank": image()}
    for s in screens:
        need(s.snapshot() == blank)
        s.templates = {blank: "blank"}
    for sku in SKUS:
        for delta in (1, 0):
            label = sku + ("+" if delta else "")
            nd.PANEL[label] = (
                "OfferWatch   /   " + sku,
                f"배송비 포함 {PRICES[sku] + 4000 + delta:,}원",
            )
            hints = [s.send(label) for s in screens]
            for s in screens:
                h = s.stable(blank)
                need(h not in s.templates)
                s.templates[h] = label
                need(s.templates == screens[0].templates)
            images[label] = image()
            for s, hint in zip(screens, hints, strict=True):
                s.close(hint)
                need(s.stable() == blank)
    return images


def episode(ask, screens, host, case, index, reverse):
    slow = case.startswith("slow")
    pattern = case.removeprefix("slow")
    slate = ask(
        "shelf",
        op="timed",
        prices=PRICES,
        ends=dict(zip(SKUS, CASES[pattern], strict=True)),
        rates={"04524": 4000, "63122": 4000},
        out=None,
        reserve="OW-C" if case == "reserved" else None,
        extra="OW-A" if case == "fee" else "",
    )
    start = slate["base"] * 1000
    need(tick() < start)
    catalog = slate["catalog"]
    slots = []
    samples = [[] for _ in screens]
    futures = {}
    order = list(range(len(screens)))[:: -1 if reverse else 1]

    def query(i, series, rev, sku):
        begin = tick()
        cart = ask("shelf", op="cart", sku=sku, zone="63122")
        bill = {
            "series": series,
            "rev": rev,
            "sku": sku,
            "zone": "63122",
            "quantity": 1,
            "currency": "KRW",
            "until": catalog[sku]["until"],
            **cart,
        }
        if slow:
            time.sleep(0.7)
        end = tick()
        save(path(i, "reply" + str(rev)), bill)
        return {"begin": begin, "end": end, "bill": bill}

    with ThreadPoolExecutor(max_workers=4) as pool:
        for goal in range(0, DURATION + 1, 20):
            delay = start + goal - tick()
            if delay > 0:
                time.sleep(delay / 1000)
            for s, frames in zip(screens, samples, strict=True):
                frames.append([tick() - start, s.state()])
            if goal in (1000, 3000, 5000):
                rev = index * 3 + len(slots) + 1
                keys = list(
                    SKUS[:1] if case in ("join", "miss") and goal == 1000 else SKUS
                )
                if reverse and not slow:
                    keys.sort(key=lambda k: catalog[k]["until"])
                slot = {
                    "rev": rev,
                    "sent": tick(),
                    "keys": keys,
                    "results": [{} for _ in screens],
                }
                slots.append(slot)
                for i in order:
                    save(
                        path(i, "consent"),
                        {
                            "rev": rev,
                            "allowed": case != "withdraw" or goal == 1000,
                            "reset": goal == 1000,
                        },
                    )
                    save(path(i, "page"), page(LANES[i], case, rev, catalog, keys))
            need(host.poll() is None)
            if not slots:
                continue
            for i in order:
                r = slot["results"][i]
                req = path(i, "request" + str(rev))
                if "ask" not in r and req.exists():
                    r["ask"] = json.loads(req.read_bytes())
                    if case == "withdraw":
                        save(
                            path(i, "consent"),
                            {"rev": rev, "allowed": False, "reset": False},
                        )
                        r["revoked"] = tick()
                    futures[i, rev] = pool.submit(query, i, case, rev, r["ask"]["sku"])
        for slot in slots:
            for i, r in enumerate(slot["results"]):
                rev = slot["rev"]
                if "ask" in r:
                    r["quote"] = futures[i, rev].result()
                r["host"] = rows(path(i, "record"))[rev]
                need(r["host"]["rev"] == rev)
    print(
        case,
        [[r["host"]["status"] for r in x["results"]] for x in slots],
        file=sys.stderr,
        flush=True,
    )
    return {"case": case, "slate": slate, "slots": slots, "frames": samples}


def main():
    need(
        Path.cwd() == Path("/lab")
        and not Path("/home").exists()
        and socket.if_nameindex() == [(1, "lo")]
    )
    need(
        not {"DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"}
        & os.environ.keys()
    )
    os.umask(0o077)
    mode = sys.argv[1]
    keys = list(CASES)
    if mode == "smoke":
        keys = ["735"]
    if mode == "repeat":
        keys = list(reversed(keys[:6])) + ["slow357", "slow735", "slow753"]
    with ExitStack() as stack:
        ask = stack.enter_context(store())
        shop = ask("versions")
        print(shop, file=sys.stderr, flush=True)
        screens = [stack.enter_context(nd.desktop()) for _ in LANES]
        images = calibrate(screens)
        save(
            Path("/tmp/lanes"),
            [
                {
                    "bus": s.env["DBUS_SESSION_BUS_ADDRESS"],
                    "format": fmt,
                    "policy": "timed" if exact else "plain",
                }
                for s, (fmt, exact) in zip(screens, LANES, strict=True)
            ],
        )
        for i, lane in enumerate(LANES):
            save(path(i, "page"), page(lane, "start", 0, {}, []))
            save(path(i, "consent"), {"rev": 0, "allowed": True})
            for field in ("activity", "record"):
                path(i, field).write_text("")
        with worker() as (host, versions):
            events = [
                episode(ask, screens, host, case, j, mode == "repeat")
                for j, case in enumerate(keys)
            ]
        logs = [
            {
                "activity": rows(path(i, "activity")),
                "initial": rows(path(i, "record"))[0],
            }
            for i in range(len(screens))
        ]
        print(
            compact(
                {
                    "shop": shop,
                    "environment": versions,
                    "events": events,
                    "logs": logs,
                    "images": images,
                    "templates": screens[0].templates,
                    "lanes": LANES,
                }
            )
        )


if __name__ == "__main__":
    main()

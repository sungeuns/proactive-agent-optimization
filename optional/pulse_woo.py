"""Private, disposable WordPress trial for the local refresh signal."""

import argparse
import hashlib
import json
import re
import secrets
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import pack_woo
from tools.sale_times import require

from . import parcel_live, url_woo
from .woo import runtime

REPORT = runtime.ROOT / "results/pulse-woo.json"


@contextmanager
def shop(*, active=True):
    """Replicate parcel_live.shop and expose the private signal directory."""
    original = runtime.HERE
    source = (original / "bootstrap.php").read_text()
    role = """
if ($role==='pulse_woo') {require __DIR__.'/../pulse_woo.php';exit(1);}
if ($role==='parcel_live') {require __DIR__.'/../parcel_live.php';exit(1);}
if ($role==='url_woo') {require __DIR__.'/../url_woo.php';ow_reply(uw_run($input));}
"""
    for marker, body in [
        ("if ($role==='store_return')", role),
        (
            "$_SERVER['REMOTE_ADDR']='127.0.0.1';",
            url_woo.ENTRY
            + parcel_live.LOAD
            + """
define('OFFERWATCH_PULSE_DIR',$dir.'/private-pulse');
if ($role==='pulse_woo' && ($input['public_root']??false)) $_SERVER['DOCUMENT_ROOT']=$dir;
""",
        ),
    ]:
        require(source.count(marker) == 1)
        source = source.replace(marker, body + marker)
    source = source.replace("__DIR__", "'" + str(original).replace("'", "\\'") + "'")
    source = source.replace(
        "['prices','cart_window']", "['prices','cart_window','pulse_woo']"
    )
    unpack = runtime.unpack
    private = None
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        release = Path(tmp) / pack_woo.PULSE_ZIP.name
        release.write_bytes(pack_woo.pulse_package())

        def install(dest):
            nonlocal private
            unpack(dest)
            pack_woo._install(dest, pack_woo.DELIVERY_ZIP, pack_woo.DELIVERY_FILES)
            pack_woo._install(dest, release, pack_woo.PULSE_FILES)
            private = dest / "private-pulse"
            private.mkdir(mode=0o700)

        (Path(tmp) / "bootstrap.php").write_text(source)
        with (
            patch.object(runtime, "HERE", Path(tmp)),
            patch.object(runtime, "unpack", install),
            runtime.store(zone="Asia/Seoul", bytecode=True) as ask,
        ):
            items = [
                {"sku": f"PARCEL-{i:02}", "price": 97000 if i == 3 else 111000}
                for i in range(1, 13)
            ]
            ids = ask("seed", items=items, cost=4000, threshold=100000)["ids"]
            ids = {v["sku"]: ids[v["sku"]] for v in items}
            ask("url_woo", op="style", style="normal")
            approval = ask("parcel_live", op="install")
            index = ask("url_woo", op="index", ids=ids)
            if active:
                ask("pulse_woo", op="activate")
                require((private / "pulse.json").is_file())
            yield ask, index, approval, private


@contextmanager
def replacements(directory):
    """Observe actual Linux rename events, including multiple writes in one request."""
    import ctypes
    import os
    import struct

    libc = ctypes.CDLL(None)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    require(fd >= 0)
    try:
        # Include CREATE and CLOSE_WRITE to separate consecutive rename records.
        require(
            libc.inotify_add_watch(
                fd, os.fsencode(directory), 0x100 | 0x08 | 0x80 | 0x200
            )
            >= 0
        )

        def read():
            moved = 0
            while True:
                try:
                    chunk = os.read(fd, 65536)
                except BlockingIOError:
                    return moved
                pos = 0
                while pos < len(chunk):
                    _, mask, _, size = struct.unpack_from("iIII", chunk, pos)
                    pos += 16
                    require(not mask & 0x4000)
                    if (
                        mask & 0x80
                        and chunk[pos : pos + size].rstrip(b"\0") == b"pulse.json"
                    ):
                        moved += 1
                    pos += size

        yield read
    finally:
        os.close(fd)


def measure():
    with (
        shop(active=False) as (ask, _, approval, folder),
        replacements(folder) as count,
    ):
        signal = folder / "pulse.json"
        declaration = folder.parent / "delivery.json"
        prev = None
        events = []
        result = {
            "versions": ask("versions"),
            "sha256": hashlib.sha256(pack_woo.pulse_package()).hexdigest(),
            "steps": events,
        }

        def record(name, role="pulse_woo", **params):
            nonlocal prev
            if role == "pulse_woo":
                params.setdefault("op", name)
            if role == "url_woo":
                mark = secrets.token_hex(16)
                params = {
                    "op": "rest",
                    "uri": "/wp-json/wc/store/v1/products?include=12&_fields=id,prices,extensions.offerwatch-delivery&offerwatch_check="
                    + mark,
                }
            begin = time.time_ns() // 1000000
            reply = ask(role, **params)
            end = time.time_ns() // 1000000
            moves = count()
            current = json.loads(signal.read_bytes()) if signal.is_file() else None
            require(set(folder.iterdir()) == ({signal} if current else set()))
            if current:
                require(signal.stat().st_mode & 0o777 == 0o600)
            if role == "versions":
                reply = {}
            if role == "rest":
                reply = {k: reply[k] for k in ("status", "total", "shipping")}
            if role == "url_woo":
                require(reply["status"] == 200 and len(reply["rows"]) <= 1)
                row = reply["rows"][0] if reply["rows"] else {}
                quote = row.get("extensions", {}).get("offerwatch-delivery")
                require(not quote or quote["check"] == mark)
                reply = {
                    "price": row.get("prices", {}).get("price"),
                    "total": quote["total"] if quote else None,
                }
            events.append(
                {
                    "name": name,
                    "start": begin,
                    "finish": end,
                    "moves": moves,
                    "pulse": current,
                    "reply": reply,
                }
            )
            print(name, moves, current and current["next"], reply, flush=True)
            require(bool(moves) == (current is not None and prev != current))
            prev = current
            return reply

        def cart(name):
            record("cart-" + name, "rest", id=12)
            record("store-" + name, "url_woo")

        def config(name, scope):
            declaration.write_text(json.dumps(scope))
            record(name, "versions")

        require(not signal.exists())
        record("public-root", op="activate", public_root=True)
        record("public-off", op="deactivate", public_root=True)
        folder.chmod(0o755)
        record("insecure-mode", op="activate")
        record("insecure-off", op="deactivate")
        folder.chmod(0o700)
        sentinel = folder.parent / "sentinel"
        sentinel.write_text("test")
        signal.symlink_to(sentinel)
        ask("pulse_woo", op="activate")
        ask("pulse_woo", op="deactivate")
        result["symlink_ignored"] = (
            signal.is_symlink() and sentinel.read_text() == "test" and not count()
        )
        signal.unlink()
        record("activate")
        record("idle", "versions")
        cart("base")
        record("shipping", "terms", cost=3000, threshold=100000)
        cart("shipping")
        record("same-shipping", "terms", cost=3000, threshold=100000)
        record("method-off")
        cart("no-rate")
        record("method-on")
        record("rate-restored", "terms", cost=3000, threshold=100000)
        cart("restored")
        record("regular")
        cart("regular")
        record("same-product", op="regular")
        for name in ("no-stock", "in-stock", "private", "publish", "sku", "revert-sku"):
            record(name)
            cart(name)
        record("raw-control")
        cart("raw")
        record("batch")
        cart("batch")
        sale = record("schedule")
        cart("scheduled")
        for name in ("start", "end"):
            time.sleep(max(0, sale[name] + 0.15 - time.time()))
            require(json.loads(signal.read_bytes()) == prev)
            record("elapsed-" + name, "versions")
            cart(name)
        time.sleep(max(0, sale["end"] + 1.2 - time.time()))
        cart("after-end")
        items = approval["items"]
        reduced = {"10": items["10"], "12": items["12"]}
        config("reduced", approval | {"items": dict(reversed(list(reduced.items())))})
        record("excluded")
        config("same-declaration", approval | {"items": reduced})
        config(
            "changed-declared-sku", approval | {"items": reduced | {"10": "PARCEL-X"}}
        )
        config("renew", approval | {"until": approval["until"] - 180})
        config("expired", approval | {"until": int(time.time()) - 1})
        config("back", approval)
        config("invalid", approval | {"items": {"10": " "}})
        config("back-again", approval)
        config(
            "too-many",
            approval | {"items": {str(i + 10): f"S-{i}" for i in range(101)}},
        )
        config("restored", approval)
        record("production", production=True)
        record("deactivate")
        record("after-deactivation", op="inspect")
        record("orders", "orders")
        return result


WRITES = frozenset(
    [
        "activate",
        "shipping",
        "method-off",
        "method-on",
        "rate-restored",
        "regular",
        "no-stock",
        "in-stock",
        "private",
        "publish",
        "sku",
        "revert-sku",
        "batch",
        "schedule",
        "elapsed-start",
        "elapsed-end",
        "reduced",
        "changed-declared-sku",
        "renew",
        "back",
        "back-again",
        "restored",
    ]
)
ABSENT = frozenset(
    [
        "public-root",
        "public-off",
        "insecure-mode",
        "insecure-off",
        "expired",
        "invalid",
        "too-many",
        "deactivate",
        "after-deactivation",
        "orders",
    ]
)
TOTALS = {
    "base": 101000,
    "shipping": 100000,
    "no-rate": None,
    "restored": 100000,
    "regular": 99500,
    "no-stock": None,
    "in-stock": 99500,
    "private": None,
    "publish": 99500,
    "sku": 99500,
    "revert-sku": 99500,
    "raw": 98000,
    "batch": 94012,
    "scheduled": 94012,
    "start": 91000,
    "end": 91000,
    "after-end": 94012,
}


def grade(report):
    """Replay the fixed trial without loading Woo or watching the filesystem."""
    require(report["symlink_ignored"])
    rows = report["steps"]
    events = {row["name"]: row for row in rows}
    require(
        len(events) == len(rows)
        and set(events)
        == WRITES
        | ABSENT
        | {
            "idle",
            "same-product",
            "same-shipping",
            "raw-control",
            "excluded",
            "same-declaration",
            "production",
        }
        | {kind + name for kind in ("cart-", "store-") for name in TOTALS}
    )
    sale = events["schedule"]["reply"]
    require(sale["start"] < sale["end"])
    require(events["batch"]["reply"] == {"saves": 12})
    require(events["raw-control"]["reply"] == {"updated": 2})
    require(events["after-deactivation"]["reply"] == {"option": False})
    require(events["orders"]["reply"] == {"count": 0})
    full_until = events["activate"]["pulse"]["until"]
    prior = None
    previous_ms = 0
    tags = set()
    for row in rows:
        name = row["name"]
        require(previous_ms <= row["start"] <= row["finish"])
        previous_ms = row["finish"]
        require(row["moves"] == int(name in WRITES))
        signal = row["pulse"]
        require((signal is None) == (name in ABSENT))
        if signal is None:
            prior = None
            continue
        require(set(signal) == {"version", "tag", "at", "until", "ids", "next"})
        require(
            signal["version"] == "ow-pulse-1"
            and re.fullmatch("[0-9a-f]{32}", signal["tag"])
        )
        require(all(type(signal[k]) is int for k in ("at", "until", "next")))
        require(signal["at"] < signal["until"] <= signal["at"] + 86400)
        reduced = name in {
            "reduced",
            "excluded",
            "same-declaration",
            "changed-declared-sku",
        }
        require(signal["ids"] == ([10, 12] if reduced else list(range(10, 22))))
        require(signal["until"] == full_until - (180 if name == "renew" else 0))
        if row["moves"]:
            require(row["start"] // 1000 <= signal["at"] <= row["finish"] // 1000)
            require(signal["tag"] not in tags)
            tags.add(signal["tag"])
        else:
            require(signal == prior)
        prior = signal
        expected = 0
        if name in ("schedule", "cart-scheduled", "store-scheduled"):
            expected = sale["start"]
        if name in ("elapsed-start", "cart-start", "store-start"):
            expected = sale["end"]
        require(signal["next"] == expected)
    for edge in ("start", "end"):
        require(events["elapsed-" + edge]["start"] >= sale[edge] * 1000)
    require(events["cart-after-end"]["start"] >= (sale["end"] + 1) * 1000)
    offered = 0
    for name, amount in TOTALS.items():
        cart = events["cart-" + name]
        store = events["store-" + name]
        # At the exact end second Woo can still use the sale price. If a
        # slower replay misses that second it can already be back at regular.
        if name == "end":
            boundary = (sale["end"] + 1) * 1000
            if cart["start"] >= boundary:
                amount = 94012
            elif cart["finish"] >= boundary:
                require(cart["reply"]["total"] in (91000, 94012))
                amount = cart["reply"]["total"]
        require(cart["reply"]["total"] == amount)
        if amount is not None:
            require(cart["reply"]["status"] == "ready")
        target = None if name in ("sku", "scheduled", "end") else amount
        if name == "end" and store["finish"] >= (sale["end"] + 1) * 1000:
            require(store["reply"]["total"] in (None, 94012))
            target = store["reply"]["total"]
        require(store["reply"]["total"] == target)
        if target is not None:
            require(int(store["reply"]["price"]) + cart["reply"]["shipping"] == target)
            offered += 1
    return {
        "steps": len(rows),
        "renames": len(tags),
        "cart_store_pairs": len(TOTALS),
        "estimates": offered,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    fresh = parser.parse_args().measure
    data = measure() if fresh else json.loads(REPORT.read_bytes())
    print(grade(data))
    if fresh:
        REPORT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")

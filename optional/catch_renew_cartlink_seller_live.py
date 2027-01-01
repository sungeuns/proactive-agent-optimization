"""Use a disposable WooCommerce installation inside the seller shell runner."""

import json
import socket
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

ROOT = runtime.ROOT
BASE = Path(__file__).resolve().parent
PLUGIN = ROOT / "tools/offerwatch_renew_cartlink_woo.php"
PLAN = ROOT / "research/catch-renew-cartlink-seller-plan.ko.md"
FIXTURE = BASE / "catch_renew_cartlink_seller.php"
SCRIPT = BASE / "catch_renew_cartlink_seller.sh"
ORIGINAL = runtime.unpack
BOOT = BASE / "woo/bootstrap.php"


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            PLUGIN,
            PLAN,
            FIXTURE,
            SCRIPT,
            BOOT,
            Path(runtime.__file__),
        )
    }


def unpack(dest):
    ORIGINAL(dest)
    (dest / "wordpress/wp-content/plugins" / PLUGIN.name).write_bytes(
        PLUGIN.read_bytes()
    )


def need(v):
    if not v:
        raise ValueError("Invalid local seller run")


def stamp(t):
    time.sleep(max(0, t + 0.05 - time.time()))
    need(int(time.time()) == t)


def measure(run):
    version = run("versions")

    def call(op, **kwargs):
        return run("native_feed", op=op, **kwargs)

    a, b = call("seed")
    seen = {}
    samples = {}

    def record(key, op="read", *, item=a, ids=(a,), fee=5000, **kw):
        entry = call(op, id=item, ids=ids, fee=fee, **kw)
        if "body" in entry:
            samples[key] = entry.pop("body")
        entry.update(ids=ids, fee=fee, op=op)
        seen[key] = entry

    def publish(key, start, end, sale=95000, **kw):
        record(key, "write", sale=sale, start=start, end=end, **kw)

    later = int(time.time()) + 7200
    publish("uninstalled", later, later + 120)
    activation = call("activate")
    record("noConstants", ids=None, fee=None)
    for name, ids, fee in [
        ("noShipping", [a], None),
        ("noIds", None, 5000),
        ("otherId", [b], 5000),
        ("badString", [str(a)], 5000),
        ("badPair", [a, True], 5000),
        ("badShipping", [a], -1),
        ("badDuplicate", [a, a], 5000),
        ("stringShipping", [a], "5000"),
    ]:
        record(name, ids=ids, fee=fee)
    record("enabled")
    publish("other", later, later + 120, item=b)
    record("index", "list")
    record("head", "head")
    record("cross", "cross", item=b)
    record("viewPrice", "price")
    record("viewSold", "hide_stock")
    record("usd", "currency")
    for name, extra in [
        ("virtual", {"virtual": True}),
        ("tax", {"tax": "taxable"}),
        ("stock", {"stock": "outofstock"}),
        ("resetBackorders", {"backorders": "yes"}),
        ("backorders", {"managed": True, "backorders": "yes"}),
        ("hidden", {"visibility": "hidden"}),
        ("protected", {"protected": True}),
        ("private", {"status": "private"}),
        ("draft", {"status": "draft"}),
    ]:
        publish(name, later, later + 120, **extra)
    publish("equal", later, later + 120, 120000)
    publish("missingStart", None, later + 120)
    publish("missingEnd", later, None)
    publish("undated", None, None)
    publish("clear", None, None, None)
    publish("revert", later, later + 120)
    record("removed", ids=[])
    grid = call("grid", id=a, ids=[a], fee=5000, origin=later + 1200)
    start = int(time.time()) + 5
    end = start + 9
    publish("first", start + 120, end + 120)
    publish("before", start, end)
    record("firstRead")
    stamp(start)
    record("pending")
    stamp(start + 1)
    record("active", "fire", action="start")
    stamp(start + 2)
    publish("short", start, end - 1)
    record("recheck")
    publish("cancel", None, None, None)
    record("afterCancel")
    publish("restore", start, end - 1)
    stamp(end - 2)
    record("last")
    stamp(end - 1)
    record("edge")
    stamp(end)
    record("late")
    record("ended", "fire", action="end")
    return {
        "version": version,
        "sources": sources(),
        "activation": activation,
        "packages": runtime.PACKAGES,
        "start": start,
        "end": end,
        "samples": samples,
        "events": seen,
        "grid": grid,
        "final": call("orders", id=a),
    }


def main():
    need(ROOT == Path("/lab") and {x[1] for x in socket.if_nameindex()} == {"lo"})
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        template = BOOT.read_text()
        marker = "require ABSPATH.'wp-settings.php';"
        need(template.count(marker) == 1)
        constants = """
if ($role === 'native_feed') {
    if (isset($input['ids'])) define('OFFERWATCH_CARTLINK_IDS',$input['ids']);
    if (isset($input['fee'])) define('OFFERWATCH_CARTLINK_SHIPPING',$input['fee']);
}
"""
        (root / "bootstrap.php").write_text(
            template.replace(marker, constants + marker)
        )
        (root / "native_feed.php").write_bytes(FIXTURE.read_bytes())
        with (
            patch.object(runtime, "HERE", root),
            patch.object(runtime, "unpack", unpack),
            runtime.store(bytecode=True) as run,
        ):
            print(json.dumps(measure(run), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

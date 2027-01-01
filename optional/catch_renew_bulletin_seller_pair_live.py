"""Read both approved feeds and Woo's public product list on one test site."""

import json
import socket
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_bulletin_seller_live as lab
from .woo import runtime

PLAN = lab.ROOT / "research/catch-renew-bulletin-seller-pair-plan.ko.md"
PHP = lab.BASE / "catch_renew_bulletin_seller_pair.php"
SCRIPT = PHP.with_suffix(".sh")
LEGACY = lab.ROOT / "tools/offerwatch_renew_watchlist_woo.php"


def sources():
    return {
        str(p.relative_to(lab.ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            PHP,
            SCRIPT,
            PLAN,
            LEGACY,
            lab.PLUGIN,
            lab.FIXTURE,
            Path(lab.__file__),
            lab.BOOT,
            Path(runtime.__file__),
        )
    }


def unpack(dest):
    lab.unpack(dest)
    (dest / "wordpress/wp-content/plugins" / LEGACY.name).write_bytes(
        LEGACY.read_bytes()
    )


def terms(ids, start):
    return [
        [pid, 90000 + i, start + (0 if i < 25 else 4 if i < 65 else 8), start + 12]
        for i, pid in enumerate(ids)
    ]


def measure(run):
    def call(op, **kwargs):
        return run("native_feed", op=op, **kwargs)

    version = run("versions")
    ids = call("seed")
    plugins = call("activate")
    start = int(time.time()) + 10
    stored = call("schedule", rows=terms(ids, start))
    pieces = {}
    for label, t in [
        ("before", None),
        ("first", start),
        ("second", start + 4),
        ("third", start + 8),
        ("after", start + 13),
    ]:
        if t is not None:
            lab.stamp(t)
        pieces[label] = call("read", ids=ids)
    return {
        "version": version,
        "plugins": plugins,
        "inputs": sources(),
        "packages": runtime.PACKAGES,
        "ids": ids,
        "stored": stored,
        "start": start,
        "pieces": pieces,
    }


def main():
    lab.need(lab.ROOT == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with tempfile.TemporaryDirectory() as directory:
        here = Path(directory)
        marker = "require ABSPATH.'wp-settings.php';"
        boot = lab.BOOT.read_text()
        lab.need(boot.count(marker) == 1)
        constants = """
if ($role==='native_feed' && isset($input['ids'])) {
    define('OFFERWATCH_BULLETIN_IDS',$input['ids']);
    define('OFFERWATCH_WATCHLIST_IDS',$input['ids']);
}
"""
        (here / "bootstrap.php").write_text(boot.replace(marker, constants + marker))
        base = lab.FIXTURE.read_text().split("function ow_native_feed(")[0]
        lab.need(base.count("$i<=305;") == 1)
        fixture = base.replace("$i<=305;", "$i<=100;") + PHP.read_text().removeprefix(
            "<?php"
        )
        (here / "native_feed.php").write_text(fixture)
        with (
            patch.object(runtime, "HERE", here),
            patch.object(runtime, "unpack", unpack),
            runtime.store(bytecode=True) as run,
        ):
            print(json.dumps(measure(run), separators=(",", ":")))


if __name__ == "__main__":
    main()

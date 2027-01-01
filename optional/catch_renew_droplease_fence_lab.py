"""Run DropGate's existing isolated host with a single guarded mutation site."""

import os
import socket
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_dropgate_woo_live as shop

original_install = shop.install
original_guest = shop.guest
HERE = shop.HERE


def render(body, edits):
    for before, after in edits:
        if body.count(before) != 1:
            raise ValueError("template drift")
        body = body.replace(before, after)
    return body


def install(home):
    original_install(home)
    (home / "lease.php").write_bytes(
        (HERE / "catch_renew_droplease_fence.php").read_bytes()
    )
    gate = home / "gate.php"
    body = render(
        gate.read_text(),
        [
            (
                "offerwatch_patch_guard();",
                "offerwatch_patch_guard(); require_once __DIR__.'/lease.php';",
            ),
            (
                "ow_reply([gate_marker(),gate_fee()]);",
                "lease_write(0,0,0); ow_reply([gate_marker(),gate_fee()]);",
            ),
            ("$pending=null;", "$pending=null; $guard=null;"),
            (
                "        $begin=gate_now();",
                "        $term=$input['amount'][4]??0; gate_assert(in_array($term,[0,100,210,350,650],true));\n        $guard=lease_guard(intdiv($marker,2));\n        $begin=gate_now();",
            ),
            (
                "        $marker+=2;",
                "        $marker+=2; lease_write(intdiv($marker,2),$term,0);",
            ),
            ("'version','pending')+", "'version','pending','guard')+"),
        ],
    )
    gate.write_text(body)


@contextmanager
def guest(home, **private):
    src = HERE / "catch_renew_dropgate_woo_cart.php"
    (home / src.name).write_text(
        render(
            src.read_text(),
            [("$quote=ow_warm_quote($id);", "$quote=lease_grant(ow_warm_quote($id));")],
        )
    )
    with patch.object(shop, "HERE", home), original_guest(home, **private) as cart:
        yield cart


if __name__ == "__main__":
    if not (
        HERE == Path("/lab/optional")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and len(sys.argv) == 1
    ):
        raise SystemExit(1)
    os.umask(0o077)
    with (
        tempfile.TemporaryDirectory() as folder,
        patch.object(shop, "install", install),
        patch.object(shop, "guest", guest),
    ):
        shop.run(Path(folder))

"""Actual opt-in plugin installation in a networkless temporary shop."""

import json
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstbadge_manual_live as manual

HERE = manual.HERE
runtime = manual.runtime
NAME = "offerwatch-firstbadge"
PLUGIN = runtime.ROOT / "woocommerce" / NAME / (NAME + ".php")


def prepare(folder):
    manual.prepare(folder)
    (folder / "trial.php").write_bytes(
        Path(__file__)
        .with_suffix(".php")
        .with_name("catch_renew_firstbadge_auto.php")
        .read_bytes()
    )
    p = folder / "manual.php"
    marker = "if ($op==='read'){"
    code = p.read_text()
    manual.fmt.need(code.count(marker) == 1)
    p.write_text(
        code.replace(
            marker,
            """if ($input['summary']??false) add_filter('ow_firstbadge_placement',static fn()=>'summary');
if ($input['override']??false) add_filter('woocommerce_product_get_price',static fn()=>'135000');
"""
            + marker,
        )
    )


def run(ask, reverse):
    def call(op, **kwargs):
        return ask("badge", op=op, **kwargs)

    data = {"versions": ask("versions"), "seed": call("seed"), "actions": []}
    actions = data["actions"]

    def action(name, **params):
        r = call("auto", action=name, **params)
        actions.append({"action": name, "params": params, "result": r})
        print(name, params, r, file=sys.stderr, flush=True)

    def read(name, summary=False, override=False):
        api = call("read", override=override)["api"]
        result = call("page", summary=summary, override=override)
        actions.append({"action": "read", "name": name, "result": result, "api": api})
        print(
            name,
            api["price"],
            bool(api["extension"]),
            result["html"].count("data-ow-history"),
            file=sys.stderr,
            flush=True,
        )

    def save(price):
        result = call("write", price=price, mode="keep", markup="")
        actions.append({"action": "price", "price": price, "result": result})

    action("activate")
    action("form")
    read("before")
    for state in ("bad", "guest", "enable"):
        action("edit", state=state)
    action("form")
    read("first")
    middle = 104000 if reverse else 120000
    save(middle)
    save(105000)
    read("same" if reverse else "again")
    read("summary", summary=True)
    read("override", override=True)
    save(105000)
    read("repeat")
    for price in (106000, 103000, 109000, 119000, 105000):
        save(price)
    read("rolled")
    action("second")
    action("stock", yes=False)
    read("unavailable")
    action("stock", yes=True)
    read("restored")
    action("edit", state="disable")
    read("disabled")
    action("edit", state="enable")
    read("reenabled")
    action("private")
    read("public_again")
    action("edit", state="enable")
    read("before_reset")
    action("deactivate")
    action("activate")
    read("after_reset")
    return data


def capture():
    unpack = runtime.unpack

    def install(dest):
        unpack(dest)
        root = dest / "wordpress/wp-content/plugins" / NAME
        root.mkdir()
        (root / PLUGIN.name).write_bytes(PLUGIN.read_bytes())

    with tempfile.TemporaryDirectory() as td:
        prepare(Path(td))
        with (
            patch.object(runtime, "HERE", Path(td)),
            patch.object(runtime, "unpack", install),
        ):
            for zone in ("Asia/Seoul", "UTC"):
                with runtime.store(zone, bytecode=True) as ask:
                    print(
                        json.dumps(run(ask, zone == "UTC"), ensure_ascii=False),
                        flush=True,
                    )


if __name__ == "__main__":
    manual.fmt.need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    capture()

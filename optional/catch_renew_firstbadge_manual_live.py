"""Capture genuine product HTML inside a disposable, network-disabled WordPress installation."""

import json
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstbadge as fmt

from .woo import runtime

HERE = Path(__file__).resolve().parent


def prepare(folder):
    source = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    fmt.need(source.count(tag) == 1)
    (folder / "bootstrap.php").write_text(
        source.replace(
            tag, "if ($role==='badge') require __DIR__.'/manual.php';\n" + tag
        )
    )
    (folder / "manual.php").write_bytes(
        (HERE / "catch_renew_firstbadge_manual.php").read_bytes()
    )


def run(ask):
    def send(op, **kwargs):
        return ask("badge", op=op, **kwargs)

    data = {"versions": ask("versions"), "seed": send("seed"), "steps": []}

    def write(name, price, mode="keep", markup=""):
        save = send("write", mode=mode, price=price, markup=markup)
        read = send("read")
        page = send("page")
        data["steps"].append({"name": name, "write": save, "read": read, "page": page})

    write("plain", 105000, "short")
    for name, middle in (("again", 120000), ("same", 104000)):
        row = fmt.record("demo", "OW-D", 1, [105000, middle, 105000])
        send("write", mode="short", price=middle, markup="")
        write(name, 105000, "short", fmt.badge(row))
    write("filtered", 105000, "filtered", fmt.badge(row))
    write("body", 105000, "body", fmt.badge(row))
    write("stale", 135000)
    return data


if __name__ == "__main__":
    fmt.need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with tempfile.TemporaryDirectory() as td:
        prepare(Path(td))
        with (
            patch.object(runtime, "HERE", Path(td)),
            runtime.store(bytecode=True) as ask,
        ):
            print(json.dumps(run(ask), ensure_ascii=False))

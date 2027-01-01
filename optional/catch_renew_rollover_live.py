"""Read real WooCommerce sale, storage and guest cart boundaries in an offline lab."""

import json
import secrets
import shutil
import socket
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_native_wire as native
from . import catch_renew_relabel as lab

wire = native.wire
rt = lab.trial.rt
now, need = wire.now, wire.need
HERE = Path(__file__).resolve().parent


def prepare(temp):
    lab.reassign(temp)
    shutil.copyfile(HERE / "catch_renew_rollover.php", temp / "rollover.php")
    path = temp / "bootstrap.php"
    anchor = "ow_reply(ow_fixture($role,$input));"
    source = path.read_text()
    need(source.count(anchor) == 1)
    path.write_text(
        source.replace(
            anchor,
            "if ($role==='rollover') require __DIR__.'/rollover.php';\n" + anchor,
        )
    )


def quote(verifier, sku):
    begin = now()
    query = wire.request(sku, secrets.token_hex(12), begin + 7000)
    status, body = verifier.quote(query)
    end = now()
    need(status == 200)
    value = json.loads(body)
    return [begin, value[7], end, *value[3:6]]


def run(index):
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        prepare(temp)
        with (
            patch.object(rt, "HERE", temp),
            native.store() as (ask, ids, port, key, log),
        ):
            v = native.Verifier(ids, port, key)
            before = ask("orders")["count"]
            versions = ask("versions")
            for op in ("reset", "normal", "again"):
                setup = ask("wake", op=op, round=index)
            end = setup[0][-1]
            need(all(r[-1] == end for r in setup))

            def read(op):
                return ask("rollover", op=op, round=index, end=end)

            def carts():
                return [quote(v, name) for name in ("WX-101", "WX-105")]

            pre = read("read")
            active = carts()
            # Arm just before the end; no clock override or synthetic PHP time.
            time.sleep(max(0, (end + 24 - now()) / 1000))
            at = read("fire")
            with ThreadPoolExecutor(max_workers=1) as worker:
                samples = worker.submit(read, "scan")
                boundary = carts()
                scan = samples.result(timeout=5)
            post = read("read")
            final = carts()
            batch = read("batch")
            renewed = ask("wake", op="again", round=index)
            stale = read("stale")
            after = ask("orders")["count"]
            requests = [json.loads(s) for s in log.read_text().splitlines()]
            return {
                "versions": versions,
                "round": index,
                "end": end,
                "before": before,
                "after": after,
                "pre": pre,
                "at": at,
                "scan": scan,
                "post": post,
                "batch": batch,
                "renewal": renewed[0][-1],
                "stale": stale,
                "carts": {"pre": active, "at": boundary, "post": final},
                "codes": [r[7] for r in requests],
                "sessions": max(r[4] for r in requests),
            }


if __name__ == "__main__":
    need(Path.cwd() == Path("/lab") and [x for _, x in socket.if_nameindex()] == ["lo"])
    print(json.dumps([run(i) for i in range(2)], separators=(",", ":")))

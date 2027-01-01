"""Actual local TLS and process timing. See the disposable namespace wrapper."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_crossing as lab
from . import catch_renew_finishline_live as first
from .catch_renew_finishline_live import (
    APP,
    HERE,
    OUT,
    agent,
    need,
    now,
    receive,
    ref,
    runtime,
    shop,
    write,
)

JS = HERE / "catch_renew_crossing_browser.cjs"


def episode(browser, ask, base, frames, zone, method, group):
    db, raw = base / "trial.db", base / "trial.csv"
    shutil.copyfile(base / (zone + ".db"), db)
    head, doc, quotes, expected = lab.packet(frames, group, zone, method)
    evidence = {"method": method, "live": {}}
    lock = threading.Lock()

    def cart(sku, handle):
        started = now()
        c = ask("shelf", op="cart", sku=sku, zone=zone)
        ended = now()
        with lock:
            evidence["live"][sku] = [started, c, ended]
            write(browser, {"handle": handle, "response": c})

    write(
        browser,
        {
            "op": "run",
            "method": method,
            "doc": doc,
            "zone": zone,
            "head": head,
            "group": quotes,
            "fail": group["fail"],
        },
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = []
        while True:
            m = receive(browser)
            op = m["op"]
            if op == "done":
                evidence["page"] = m["result"]
                evidence["wire"] = m["log"]
                break
            need(op in ("inspect", "cart"))
            request = m["data"]
            if op == "inspect":
                need(request["raw"] == expected and "checked" not in evidence)
                evidence["inspect"] = now()
                raw.write_text(expected)
                checked = agent("inspect", db, raw)
                evidence["checked"] = checked
                for item in checked["items"]:
                    need(item["until"] >= request["until"])
                    item["until"] = request["until"]
                evidence["returned"] = now()
                write(browser, {"handle": m["handle"], "response": checked})
            else:
                sku = request["sku"]
                need(
                    request
                    == {
                        "sku": sku,
                        "zone": zone,
                    }
                )
                need(sku in {x["sku"] for x in evidence["checked"]["items"]})
                calls.append(pool.submit(cart, sku, m["handle"]))
        for task in calls:
            task.result()
    return evidence


def measure(ask, browser, rep, smoke):
    data = {"versions": ask("versions"), "ids": ask("shelf", op="setup"), "worlds": {}}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, name in enumerate(ref.WORLD[:: -1 if rep else 1]):
            with tempfile.TemporaryDirectory() as home:
                base = Path(home)
                frames = first.changes(ask, name, base, pool)
                w = data["worlds"][name] = {"frames": frames, "groups": {}}
                for j, z in enumerate(ref.ZONE[:: -1 if rep else 1]):
                    group = w["groups"][z] = {
                        "public": ask("shelf", op="public"),
                        "fail": bool(
                            (ref.WORLD.index(name) + ref.ZONE.index(z) + rep) % 2
                        ),
                    }
                    group["start"] = now()
                    jobs = {
                        k: pool.submit(ask, "shelf", op="cart", zone=z, sku=k)
                        for k in ref.SKU
                    }
                    group["bills"] = {k: v.result() for k, v in jobs.items()}
                    group["end"] = now()
                    for k, b in group["bills"].items():
                        lab.app.cart_equal(b, frames[2]["carts"][z][k])
                    offset = (i * 2 + j + 4 * rep) % 8
                    order = lab.METHODS[offset:] + lab.METHODS[:offset]
                    group["records"] = []
                    if smoke:
                        group["fail"] = True
                    for method in (
                        ["history-html", "joined-json", "parallel"] if smoke else order
                    ):
                        trial = episode(browser, ask, base, frames, z, method, group)
                        group["records"].append(trial)
                        t = trial["page"]
                        print(
                            rep,
                            name,
                            z,
                            method,
                            len(t["visible"]),
                            len(t["trips"]),
                            t["finished"] - t["start"],
                            t["end"] - t["start"],
                            flush=True,
                        )
                    if smoke:
                        break
            if smoke:
                break
    data["end"] = ask("shelf", op="close")
    return data


def main():
    need(
        socket.if_nameindex() == [(1, "lo")]
        and str(HERE) == "/lab/optional"
        and not list(OUT.iterdir())
    )
    need(sys.argv[1:] in (["--smoke"], ["--measure"]))
    smoke = sys.argv[1:] == ["--smoke"]
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    need(src.count(tag) == 1)
    files = [
        APP,
        JS,
        HERE.parent / "tools/offerwatch_renew_crossing.js",
        Path(first.__file__),
        HERE / "catch_renew_shelfstart_woo.php",
        HERE / "catch_renew_shelfstart_woo_live.py",
        HERE.parent / "tools/offerwatch_renew_finishline.js",
        Path(__file__),
        root / "bootstrap.php",
    ]
    doc = {"hashes": {p.name: lab.sha(p.read_bytes()) for p in files}, "runs": []}
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_bytes(
            (HERE / "catch_renew_shelfstart_woo.php").read_bytes()
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-days",
                "1",
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                tmp + "/key",
                "-out",
                tmp + "/cert",
            ],
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=20,
        )
        with subprocess.Popen(
            ["node", JS, tmp], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
        ) as browser:
            try:
                msg = receive(browser)
                need(msg["op"] == "ready")
                doc["browser"] = msg["version"]
                print(msg, flush=True)
                for rep in range(1 if smoke else 2):
                    with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
                        doc["runs"].append(measure(ask, browser, rep, smoke))
                    (OUT / f"through-{rep}.json").write_text(
                        json.dumps(doc, separators=(",", ":")) + "\n"
                    )
            finally:
                if browser.poll() is None:
                    write(browser, {"op": "stop"})
                    browser.stdin.close()
            need(browser.wait(timeout=10) == 0)


if __name__ == "__main__":
    main()

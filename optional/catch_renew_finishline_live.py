"""Offline Linux experiment. Run only through catch_renew_finishline_run.sh."""

import json
import os
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_finishline as lab
from . import catch_renew_shelfstart_woo_live as shop

runtime, ref, need = shop.runtime, lab.ref, lab.need
HERE = Path(__file__).parent
OUT = Path("/out")
APP = HERE.parent / "artifacts" / lab.APP
JS = HERE / "catch_renew_finishline_browser.cjs"


def now():
    return time.time_ns() // 1000000


def agent(*args):
    result = subprocess.check_output(
        [sys.executable, "-I", "-B", "-S", APP, *args], timeout=10
    )
    return json.loads(result)


def receive(browser):
    need(select.select([browser.stdout], [], [], 24)[0])
    return json.loads(browser.stdout.readline())


def write(browser, msg):
    browser.stdin.write(json.dumps(msg, separators=(",", ":")).encode() + b"\n")
    browser.stdin.flush()


def enroll(base, frame, zone):
    original, source, private = [base / (zone + x) for x in (".db", ".csv", ".private")]
    source.write_text(lab.HEADER + "\n" + lab.csv(lab.rows(frame, zone, 1)))
    private.write_text("sku,budget_krw\n" + "".join(f"{k},100000\n" for k in ref.SKU))
    need(
        agent("enroll", original, source, private, "--consent")
        == {"status": "watching", "count": 8}
    )


def episode(browser, ask, base, frames, zone, method):
    db, raw = base / "trial.db", base / "trial.csv"
    shutil.copyfile(base / (zone + ".db"), db)
    doc, expected = lab.payload(frames, zone, method)
    evidence = {
        "method": method,
        "bytes": len(doc),
        "sha": lab.sha(doc.encode()),
        "live": {},
    }
    lock = threading.Lock()

    def cart(sku, handle):
        started = now()
        c = ask("shelf", op="cart", sku=sku, zone=zone)
        ended = now()
        with lock:
            evidence["live"][sku] = [started, c, ended]
            write(browser, {"handle": handle, "response": c})

    write(browser, {"op": "run", "method": method, "doc": doc, "zone": zone})
    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = []
        while True:
            m = receive(browser)
            op = m["op"]
            if op == "done":
                evidence["page"] = m["result"]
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
                        "shop": "Lab",
                        "sku": sku,
                        "zone": zone,
                        "revision": 3,
                        "quantity": 1,
                    }
                )
                need(sku in {x["sku"] for x in evidence["checked"]["items"]})
                calls.append(pool.submit(cart, sku, m["handle"]))
        for task in calls:
            task.result()
    return evidence


def changes(ask, name, base, pool):
    frames = []
    for idx in range(3):
        update = ask(
            "shelf",
            op="change",
            prices=dict(zip(shop.SKUS, shop.CATALOG[idx], strict=True)),
            rates={"04524": 4000, "63122": 4000 + int(idx == 1)},
            out="OW-H" if idx == 1 else None,
            reserve=[None, "OW-C", "OW-D"][idx] if name == "reserved" else None,
            extra=["", "OW-B", "OW-A"][idx] if name == "fee" else "",
        )
        p = ask("shelf", op="public")
        jobs = {
            (z, k): pool.submit(ask, "shelf", op="cart", zone=z, sku=k)
            for z in ref.ZONE
            for k in ref.SKU
        }
        carts = {z: {k: jobs[z, k].result() for k in ref.SKU} for z in ref.ZONE}
        frames.append({"state": update, "public": p, "carts": carts})
        if idx == 0:
            for z in ref.ZONE:
                enroll(base, frames[0], z)
    return frames


def measure(ask, browser, rep, smoke):
    data = {"versions": ask("versions"), "ids": ask("shelf", op="setup"), "worlds": {}}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, name in enumerate(ref.WORLD[:: -1 if rep else 1]):
            with tempfile.TemporaryDirectory() as home:
                base = Path(home)
                frames = changes(ask, name, base, pool)
                w = data["worlds"][name] = {"frames": frames, "groups": {}}
                for j, z in enumerate(ref.ZONE[:: -1 if rep else 1]):
                    offset = (i * 2 + j + 3 * rep) % 6
                    order = lab.METHODS[offset:] + lab.METHODS[:offset]
                    records = w["groups"][z] = []
                    for method in ["history-json"] if smoke else order:
                        trial = episode(browser, ask, base, frames, z, method)
                        records.append(trial)
                        t = trial["page"]
                        print(
                            rep,
                            name,
                            z,
                            method,
                            len(t["visible"]),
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
        HERE / "catch_renew_shelfstart_woo.php",
        HERE / "catch_renew_shelfstart_woo_live.py",
        HERE.parent / "tools/offerwatch_renew_finishline.js",
        Path(__file__),
        root / "bootstrap.php",
    ]
    doc = {"hashes": {p.name: lab.sha(p.read_bytes()) for p in files}, "runs": []}
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_bytes(files[2].read_bytes())
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        with subprocess.Popen(
            ["node", JS], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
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

"""Short, isolated browser trial. No existing user or merchant cart is accessible."""

import json
import os
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_finishline_live as first
from . import catch_renew_finishline_native_live as native

runtime, lab, ref = first.runtime, first.lab, first.ref
now, need, OUT = first.now, first.need, first.OUT
ARMS = ("fresh", "targeted", "public", "loop")


def chunk(ask, arm, zone, keys):
    strategy = "loop" if arm == "loop" else "reset"
    t = now()
    data = ask("shelf", op="native", which=strategy, skus=keys, zone=zone)
    packet = {"keys": keys, "start": t, "data": data, "end": now()}
    need(data["outer"] == (None if arm == "loop" else 207))
    need(len(data["rows"]) == 2 * len(keys))
    parsed = {}
    for i, key in enumerate(keys):
        row, clear = data["rows"][i * 2 : i * 2 + 2]
        need(clear == {"cleared": True, "status": 200})
        result = {k: data[k] for k in ("started", "finished")}
        if row["status"] == 400:
            result.update(row)
        else:
            need(
                row["status"] == 201
                and row["items"] == [[key, ref.IDS[key], 1]]
                and row["zone"] == zone
            )
            result["status"] = 201
            result.update(
                zip(["unit", "shipping", "fee", "total"], row["costs"], strict=True)
            )
        parsed[key] = result
    return packet, parsed


def race(browser, ask, base, frames, zone, arm):
    if arm == "fresh":
        return first.episode(browser, ask, base, frames, zone, arm)
    jobs = []
    by_key = {}
    original = first.agent
    with ThreadPoolExecutor(max_workers=2) as pool:

        def submit(keys):
            half = (len(keys) + 1) // 2
            for group in (keys[:half], keys[half:]):
                if group:
                    task = pool.submit(chunk, ask, arm, zone, group)
                    jobs.append(task)
                    by_key.update(dict.fromkeys(group, task))

        def inspect(*args):
            if arm != "targeted":
                submit(list(ref.SKU))
            answer = original(*args)
            if arm == "targeted":
                submit([x["sku"] for x in answer["items"]])
            return answer

        def lookup(role, **data):
            need(role == "shelf" and data["op"] == "cart" and data["zone"] == zone)
            sku = data["sku"]
            return by_key[sku].result()[1][sku]

        with patch.object(first, "agent", inspect):
            evidence = first.episode(browser, lookup, base, frames, zone, arm)
        evidence["batches"] = [x.result()[0] for x in jobs]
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
                    offset = (i * 2 + j + 2 * rep) % 4
                    order = ARMS[offset:] + ARMS[:offset]
                    records = w["groups"][z] = []
                    for method in ["targeted", "public"] if smoke else order:
                        trial = race(browser, ask, base, frames, z, method)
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
        and str(first.HERE) == "/lab/optional"
        and not list(OUT.iterdir())
    )
    need(sys.argv[1:] in (["--smoke"], ["--measure"]))
    smoke = sys.argv[1:] == ["--smoke"]
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    files = [
        first.APP,
        first.JS,
        native.SHELF,
        first.HERE / "catch_renew_shelfstart_woo_live.py",
        first.HERE.parent / "tools/offerwatch_renew_finishline.js",
        Path(first.__file__),
        root / "bootstrap.php",
        native.SOURCE,
        Path(__file__),
    ]
    doc = {"hashes": {p.name: lab.sha(p.read_bytes()) for p in files}, "runs": []}
    op = "if ($input['op']==='close')"
    shelf = native.SHELF.read_text()
    php = native.SOURCE.read_text()
    js = first.JS.read_text()
    need(
        src.count(tag)
        == shelf.count(op)
        == php.count("?[1]:[4,8]")
        == js.count("until = start + 2000")
        == 1
    )
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(
            src.replace(tag, first.shop.HOOK + tag)
        )
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(
                op, "if ($input['op']==='native') require __DIR__.'/native.php';\n" + op
            )
        )
        (runtime.HERE / "native.php").write_text(
            php.replace("?[1]:[4,8]", "?[1]:[1,2,3,4]")
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        brief = runtime.HERE / "page.cjs"
        brief.write_text(js.replace("until = start + 2000", "until = start + 1400"))
        with subprocess.Popen(
            ["node", brief], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
        ) as browser:
            try:
                msg = first.receive(browser)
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
                    first.write(browser, {"op": "stop"})
                    browser.stdin.close()
            need(browser.wait(timeout=10) == 0)


if __name__ == "__main__":
    main()

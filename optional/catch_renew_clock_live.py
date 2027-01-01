"""Eight simultaneous private framebuffers, MCP sessions and SQLite watches."""

import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_choice as watch

from . import catch_renew_clock_cases as plan
from .catch_renew_reprice_live import (
    HERE,
    MS,
    NS,
    lab,
    nd,
    need,
    observation,
    runtime,
    shop,
    sleep_until,
    stamp,
)


def templates(screens):
    sample = screens[0]
    tags = {sample.stable(): "blank"}
    images = {"blank": base64.b64encode(zlib.compress(sample.pixels())).decode()}
    for k in list(plan.SKUS[:3]) + ["OW-F"]:
        for amount in [99000, 100000] if k == "OW-B" else [99000]:
            label = f"{k}/{amount}"
            nd.PANEL[label] = (f"OfferWatch   /   {k}", f"배송비 포함 {amount:,}원")
            hint = sample.send(label)
            key = sample.stable(next(iter(tags)))
            need(key not in tags)
            tags[key] = label
            images[label] = base64.b64encode(zlib.compress(sample.pixels())).decode()
            sample.close(hint)
            need(sample.stable() == next(iter(tags)))
    for s in screens:
        s.templates = tags
        need(s.state() == "blank")
    return {"images": images, "templates": tags}


@contextmanager
def connection(db):
    p = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-B",
            "-S",
            "/lab/tools/offerwatch_renew_choice.py",
            "mcp",
            db,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    def call(method, **params):
        msg = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        if method.startswith("notifications/"):
            msg.pop("id")
        p.stdin.write(json.dumps(msg).encode() + b"\n")
        p.stdin.flush()
        if "id" in msg:
            return json.loads(p.stdout.readline())["result"]

    def read():
        response = call("resources/read", uri=watch.URI)
        return json.loads(response["contents"][0]["text"])["items"]

    try:
        need(
            call(
                "initialize",
                protocolVersion="2025-11-25",
                clientInfo={"name": "clock-lab", "version": "1.0"},
                capabilities={},
            )["capabilities"]
            == {"resources": {}}
        )
        call("notifications/initialized")
        need(call("resources/list")["resources"][0]["uri"] == watch.URI and not read())
        yield read
    finally:
        p.stdin.close()
        need(p.wait(timeout=8) == 0)
        p.stdout.close()


def samples(screens, start):
    frames = []
    for i in range(245):
        sleep_until((start + 25 * i) * MS)
        frames.append([[NS(), s.state()] for s in screens])
    return frames


def case(ctx, desk, scene, j, reverse):
    first, mid, last = plan.stages(scene)
    ask = ctx[0]

    def publish(args):
        return ask("shelf", op="clock", **args)

    def quote(k):
        return observation(ctx, k, plan.ZONE)

    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        lanes = []
        streams = []
        signup = publish(first)
        for i in range(len(desk)):
            fmt, timed, history = plan.arm(i, j, reverse)
            db = temp / str(i)
            row, _, size = plan.read(signup, fmt, timed)
            need(
                watch.update(
                    db, "enroll", rows=[row], prefs=plan.policy(scene), consent=True
                )
                == {"count": 8}
            )
            lanes.append(
                {
                    "format": fmt,
                    "timed": timed,
                    "history": history,
                    "bytes": size,
                    "joined": stamp(),
                    "turns": [],
                }
            )
            streams.append(stack.enter_context(connection(db)))
        missing = publish(mid)
        for i, r in enumerate(lanes):
            need(watch.update(temp / str(i), "revoke", sku="OW-G") == {"revoked": True})
            r["withdrawn"] = stamp()
        sale = publish(last)
        start = sale["base"] * 1000
        proof = {k: quote(k) for k in ("OW-A", "OW-B", "OW-C", "OW-F")}
        print(
            "preparation slack",
            start - stamp(),
            [d.state() for d in desk],
            file=sys.stderr,
            flush=True,
        )
        need(stamp() < start and all(d.state() == "blank" for d in desk))
        used = [set() for d in desk]
        cutoffs = []
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        job = pool.submit(samples, desk, start)
        sleep_until(start * MS)
        for i, r in enumerate(lanes):
            batch = []
            for page in [missing, sale] if r["history"] else [sale]:
                row, ends, size = plan.read(page, r["format"], r["timed"])
                r["bytes"] += size
                batch.append(row)
            cutoffs.append(ends)
            watch.update(temp / str(i), "scan", rows=batch)
            r["ready"] = NS()
            r["pending"] = [p["sku"] for p in streams[i]()]
        for turn in range(3):
            sleep_until((start + 100 + 2000 * turn) * MS)
            for i, r in enumerate(lanes):
                pending = streams[i]()
                now = NS()
                ends = cutoffs[i]
                candidates = [
                    p
                    for p in pending
                    if p["sku"] not in used[i]
                    and (not r["timed"] or ends[p["sku"]] > now // MS + 1000)
                ]
                rec = {"at": now}
                r["turns"].append(rec)
                if not candidates:
                    continue
                c = min(candidates, key=lambda x: (ends[x["sku"]] or 0, x["sku"]))
                k = c["sku"]
                used[i].add(k)
                rec["sku"] = k
                rec["cart"] = quote(k)
                bill = rec["cart"][2]["bill"]
                expiry = sale["catalog"][k]["until"]
                again = streams[i]()
                need(c in again)
                payload = {a: b for a, b in c.items() if a != "price"}
                payload.update(
                    total=bill.get("total"),
                    observed_ms=rec["cart"][1] // MS,
                    available=bill["status"] == 201,
                )
                rec["after"] = NS()
                if stamp() + 1000 >= expiry:
                    continue
                result = watch.update(temp / str(i), "confirm", quote=payload)
                rec["ok"] = result["confirmed"]
                if result["confirmed"] and stamp() + 1000 < expiry:
                    label = f"{k}/{result['price']}"
                    before = NS()
                    hint = desk[i].send(label, 780)
                    rec["issued"] = [before, NS(), hint]
                    need(
                        not watch.update(temp / str(i), "confirm", quote=payload)[
                            "confirmed"
                        ]
                    )
        frames = job.result()
        need(all(s.state() == "blank" for s in desk))
        print(
            scene,
            [sum("issued" in t for t in r["turns"]) for r in lanes],
            file=sys.stderr,
            flush=True,
        )
        return {
            "scene": scene,
            "signup": signup,
            "missing": missing,
            "sale": sale,
            "proof": proof,
            "lanes": lanes,
            "frames": frames,
        }


def study(root, mode):
    rep = mode == "repeat"
    with ExitStack() as stack:
        ctx = stack.enter_context(lab.service(root))
        _, meta, _, _, log = ctx
        old = nd.child

        def prepared(args, env):
            if Path(args[0]).name == "dunst":
                subprocess.run(
                    ["/usr/bin/fc-list"],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    timeout=12,
                    check=True,
                )
            return old(args, env)

        with patch.object(nd, "child", prepared):
            screens = [stack.enter_context(nd.desktop()) for _ in plan.GROUPS]
        meta.update(templates(screens))
        scenes = list(plan.SCENES)[:: (-1 if rep else 1)]
        if mode == "smoke":
            scenes = ["642", "held"]
        meta["cases"] = [case(ctx, screens, s, j, rep) for j, s in enumerate(scenes)]
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
    return meta


def main(mode):
    need(
        mode in ("smoke", "first", "repeat")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and HERE == Path("/lab/optional")
    )
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    anchor = "if ($input['op']==='close')"
    fragment = (HERE / "catch_renew_clock.php").read_text().removeprefix("<?php")
    shelf = lab.SHELF.read_text()
    need(src.count(tag) == shelf.count(anchor) == 1)
    with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "HERE", Path(tmp)):
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(anchor, fragment + anchor)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        data = study(root, mode)
    print(json.dumps(data, separators=(",", ":")))


if __name__ == "__main__":
    main(sys.argv[1])

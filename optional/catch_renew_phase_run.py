"""Fresh sandbox with a single board notification per sale, local follow-up checks."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from . import catch_finish_host as original
from . import catch_renew_dispatch as trial
from . import catch_renew_dispatch_live as live
from . import catch_renew_dispatch_pace_run as pace
from .catch_renew_dispatch import ROOT, SKUS, compact, need, sha
from .catch_renew_roundtrip_live import path, rows, save, tick

ORDER = pace.ORDER
EXTRA = ["fee", "reserved", "withdraw"]
LANES = {
    "time": [("html", True), ("html", True), ("json", True), ("json", True)],
    "terms": [("html", False), ("html", True), ("json", False), ("json", True)],
}
PLAN = "research/catch-renew-phase-plan.ko.md"


def worker_file():
    src = (ROOT / "optional/catch_renew_dispatch.cjs").read_text()
    start = src.index("    async function observe(at)")
    end = src.index("    queues[i] = Promise.resolve()", start)
    hook = """    const observe = require("/lab/optional/catch_renew_phase.cjs")({
      i,format,get,price,bill,file,read,write,log,sha,daemon,execute,bus,core,assert
    });
"""
    src = src[:start] + hook + src[end:]
    key = "const rev = current.meta.rev,"
    need(src.count(key) == 1)
    return src.replace(
        key,
        """const turn = read(path(lane,"ticket")).rev;
          assert.equal(Math.ceil(turn/3),current.meta.rev);
          const rev = turn,""",
    )


def sources():
    return {
        **trial.sources(),
        **{
            p: sha((ROOT / p).read_bytes())
            for p in (
                PLAN,
                "optional/catch_renew_phase_run.py",
                "optional/catch_renew_phase.cjs",
                "optional/catch_renew_dispatch_pace_run.py",
                "tools/offerwatch_renew_phase.js",
                "tools/offerwatch_renew_evidence.js",
                "tools/offerwatch_renew_dispatch_field.js",
            )
        },
        "worker": sha(worker_file().encode()),
    }


def acquire(mode):
    need(mode in LANES)
    before = sources()
    with tempfile.TemporaryDirectory() as folder:
        worker = Path(folder) / "worker.cjs"
        worker.write_text(worker_file())
        args = original.sandbox(ROOT / "tools/offerwatch_renew_dispatch.js")[:-3]
        args[args.index(original.WORKER)] = worker
        args[args.index("/lab/finish.pyz")] = "/lab/client.js"
        args[args.index("--chdir") + 1] = "/lab"
        for src, target in (
            (ROOT / "optional", "/lab/optional"),
            (ROOT / "tools", "/lab/tools"),
            (ROOT / "artifacts/native-tools", "/lab/artifacts/native-tools"),
            (ROOT / "artifacts/woo", "/lab/artifacts/woo"),
            (Path("/etc"), "/etc"),
        ):
            need(src.resolve(strict=True) == src)
            args += ["--ro-bind", src, target]
        args += [
            "--dir",
            "/tmp/.X11-unix",
            "--tmpfs",
            "/usr/share/glvnd/egl_vendor.d",
            "--ro-bind",
            "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
            "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
            "--setenv",
            "PYTHONPATH",
            "/lab",
            "--",
            "/usr/bin/python3",
            "-B",
            "-m",
            "optional.catch_renew_phase_run",
            mode,
        ]
        raw = subprocess.check_output(
            args, env={}, stdin=subprocess.DEVNULL, timeout=360
        )
    need(before == sources())
    return {"mode": mode, "sources": before, "data": json.loads(raw)}


def episode(ask, screens, host, case, index, lanes):
    rev = index + 1
    series = f"board{rev}"
    slow = case.startswith("slow")
    pattern = case.removeprefix("slow")
    slate = ask(
        "shelf",
        op="timed",
        prices=live.PRICES,
        ends=dict(zip(SKUS, live.CASES[pattern], strict=True)),
        rates={"04524": 4000, "63122": 4000},
        out=None,
        reserve="OW-C" if case == "reserved" else None,
        extra="OW-A" if case == "fee" else "",
    )
    start = slate["base"] * 1000
    need(tick() < start)
    catalog = slate["catalog"]
    samples = [[] for _ in lanes]
    work = [[] for _ in lanes]
    order = list(range(len(lanes)))
    order = order[index % 4 :] + order[: index % 4]

    def query(i, turn, sku):
        begin = tick()
        cart = ask("shelf", op="cart", sku=sku, zone="63122")
        bill = {
            "series": series,
            "rev": turn,
            "sku": sku,
            "zone": "63122",
            "quantity": 1,
            "currency": "KRW",
            "until": catalog[sku]["until"],
            **cart,
        }
        if slow:
            time.sleep(0.7)
        end = tick()
        save(path(i, "reply" + str(turn)), bill)
        return {"begin": begin, "end": end, "bill": bill}

    with ThreadPoolExecutor(max_workers=4) as pool:
        for goal in range(0, live.DURATION + 1, 20):
            delay = start + goal - tick()
            if delay > 0:
                time.sleep(delay / 1000)
            for screen, frames in zip(screens, samples, strict=True):
                frames.append([tick() - start, screen.state()])
            if goal == 160:
                sent = tick()
                for i in order:
                    save(path(i, "consent"), {"rev": rev, "allowed": True})
                    save(
                        path(i, "page"),
                        live.page(lanes[i], series, rev, catalog, list(SKUS)),
                    )
            need(host.poll() is None)
            if goal < 160:
                continue
            for i in order:
                turn = 3 * index + len(work[i]) + 1
                req = path(i, "request" + str(turn))
                if len(work[i]) < 3 and req.exists():
                    reqinfo = json.loads(req.read_bytes())
                    item = {"ask": reqinfo}
                    if case == "withdraw":
                        save(path(i, "consent"), {"rev": rev, "allowed": False})
                        item["revoked"] = tick()
                    item["quote"] = pool.submit(query, i, turn, reqinfo["sku"])
                    work[i].append(item)
        for batch in work:
            for item in batch:
                item["quote"] = item["quote"].result()
    reports = [rows(path(i, "record"))[rev] for i in range(4)]
    counts = [sum(s["status"] == "sent" for s in r["steps"]) for r in reports]
    print(case, counts, file=sys.stderr, flush=True)
    return {
        "case": case,
        "slate": slate,
        "sent": sent,
        "frames": samples,
        "work": work,
        "reports": reports,
    }


def main(mode):
    need(
        Path.cwd() == Path("/lab")
        and not Path("/home").exists()
        and socket.if_nameindex() == [(1, "lo")]
    )
    need(
        not {"DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"}
        & os.environ.keys()
    )
    os.umask(0o077)
    lanes = LANES[mode]
    keys = ORDER + (EXTRA if mode == "terms" else [])
    with ExitStack() as stack:
        ask = stack.enter_context(live.store())
        shop = ask("versions")
        screens = [stack.enter_context(live.nd.desktop()) for _ in lanes]
        images = live.calibrate(screens)
        save(Path("/tmp/mode"), mode)
        save(
            Path("/tmp/lanes"),
            [
                {
                    "bus": screen.env["DBUS_SESSION_BUS_ADDRESS"],
                    "format": fmt,
                    "policy": "timed" if exact else "plain",
                }
                for screen, (fmt, exact) in zip(screens, lanes, strict=True)
            ],
        )
        for i, lane in enumerate(lanes):
            save(path(i, "page"), live.page(lane, "start", 0, {}, []))
            save(path(i, "consent"), {"rev": 0, "allowed": True})
            for field in ("activity", "record"):
                path(i, field).write_text("")
        with live.worker() as (host, versions):
            events = [
                episode(ask, screens, host, key, j, lanes) for j, key in enumerate(keys)
            ]
        logs = [
            {
                "activity": rows(path(i, "activity")),
                "initial": rows(path(i, "record"))[0],
            }
            for i in range(4)
        ]
        print(
            compact(
                {
                    "shop": shop,
                    "environment": versions,
                    "events": events,
                    "logs": logs,
                    "images": images,
                    "templates": screens[0].templates,
                    "lanes": lanes,
                }
            )
        )


if __name__ == "__main__":
    main(sys.argv[1])

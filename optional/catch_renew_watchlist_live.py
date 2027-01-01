"""Isolated Woo HTTP, process restart and private desktop experiment."""

import base64
import json
import os
import socket
import subprocess
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path

from tools import offerwatch_renew_watchlist as feed
from tools import offerwatch_renew_watchlist_cli as cli

from . import catch_renew_watchlist_native_live as lab
from . import native_display as nd

SITE = "https://shop.invalid"
LANES = ("fixed", "preview", "fast")


def ms():
    return time.time_ns() // 1000000


def wait(t):
    time.sleep(max(0, t - time.time()))


def worker():
    assert os.environ["DBUS_SESSION_BUS_ADDRESS"].startswith(
        "unix:path=/tmp/offer-screen-"
    )
    port, key, uid, action, lane, t0, directory, stop = json.load(sys.stdin)
    argv = [action, SITE, "--state", directory]
    if action == "add":
        argv += [
            "--sku",
            "CL-01",
            "--id",
            str(uid),
            "--budget",
            "100000",
            "--hours",
            "24",
        ]
    elif action == "remove":
        argv += ["--id", str(uid)]
    else:
        argv += ["--notify"]
    args = cli.parser().parse_args(argv)
    reads = []
    events = []

    def fetch():
        begin = ms()
        at, items = feed.download(
            HTTPConnection("127.0.0.1", port, timeout=3), {"X-Ow-Lab": key}
        )
        for k, item in items.items():
            if lane != "preview" and item.start and at < item.start:
                items[k] = item._replace(start=None, end=None, sale=None)
        reads.append([begin, ms(), at, list(items.values())])
        return at, items

    wait(t0)
    cli.execute(
        args,
        fetch,
        output=lambda obj: events.append([ms(), obj]),
        interval=2 if lane == "fast" else 24,
        limit=stop,
    )
    print(json.dumps({"http": reads, "events": events}))


def calibrate(screen):
    blank = screen.stable()
    screen.templates = {blank: "blank"}
    templates = {}

    def snap(label):
        templates[label] = base64.b64encode(zlib.compress(screen.pixels())).decode()

    snap("blank")
    for label, total in [
        ("exact", 100000),
        ("wrong", 100001),
        ("lower", 99000),
        ("exact", 100000),
    ]:
        nd.PANEL[label] = ("OfferWatch   /   CL-01", f"공개가 + 배송비  ·  {total:,}원")
        handle = screen.send(label)
        digest = screen.stable(blank)
        assert screen.templates.get(digest, label) == label
        screen.templates[digest] = label
        snap(label)
        screen.close(handle)
        assert screen.stable(digest) == blank
    assert len(screen.templates) == 4
    return templates


def trial(stack, shop, screens, case, phase):
    run, port, key, (uid,) = shop
    lanes = LANES if case == "phase" else ("preview",)
    label = case + str(phase)

    def spawn(lane, action, t0=0):
        p = stack.enter_context(
            subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "optional.catch_renew_watchlist_live",
                    "worker",
                ],
                env=screens[lane].env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
        )
        stop = (phase + 1) // 2 + 1 if lane == "fast" else 2
        json.dump(
            [port, key, uid, action, lane, t0, "/tmp/" + label + lane, stop], p.stdin
        )
        p.stdin.close()
        return p

    def read(p):
        assert p.wait(timeout=30) == 0
        return json.load(p.stdout)

    run("terms", sale=None, stock=7, shipping=5000, status="publish")
    enrolled = {lane: read(spawn(lane, "add")) for lane in lanes}
    t0 = int(time.time() + 1.9)
    start = t0 + phase
    end = start + 2
    run("terms", sale=95000, start=start, end=end)
    assert run("prices") == [120000]
    procs = {lane: spawn(lane, "follow", t0 + 0.12) for lane in lanes}
    changes = {
        "fee": {"shipping": 5001},
        "cancel": {"sale": None},
        "stock": {"stock": 0},
        "lower": {"sale": 94000},
        "hide": {"status": "private"},
    }
    change = None
    if case in changes or case == "remove":
        wait(t0 + 0.75)
        if case == "remove":
            change = read(spawn("preview", "remove"))
        else:
            run("terms", **changes[case])
            change = changes[case]
        assert time.time() < start

    frames = []

    def inspect():
        wait(start + 0.05)
        t = ms()
        status, _, _, obj = lab.request(
            port, key, lab.STORE + f"products/{uid}?_fields=" + lab.FIELDS
        )
        probe = [
            t,
            ms(),
            status,
            int(obj["prices"]["price"]) if status == 200 else None,
        ]
        wait(start + 1.015)
        t = ms()
        saved = run("tick")
        return probe, [t, ms(), saved]

    with ThreadPoolExecutor(max_workers=1) as executor:
        evidence = executor.submit(inspect)
        wait(start - 0.4)
        while time.time() < end + 0.65:
            frames.append([ms(), *[screens[lane].state() for lane in lanes]])
            time.sleep(0.034)
        probe, tick = evidence.result()
    result = {lane: read(p) for lane, p in procs.items()}
    print(
        label,
        [len(d["http"]) for d in result.values()],
        probe[2:],
        {x for row in frames for x in row[1:]},
        file=sys.stderr,
        flush=True,
    )
    return {
        "case": case,
        "phase": phase,
        "start": start,
        "end": end,
        "change": change,
        "add": enrolled,
        "probe": probe,
        "tick": tick,
        "agents": result,
        "frames": frames,
    }


def main():
    assert Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")]
    if sys.argv[1:] == ["worker"]:
        worker()
        return
    assert (
        not {"DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"}
        & os.environ.keys()
    )
    with ExitStack() as stack:
        screens = {lane: stack.enter_context(nd.desktop()) for lane in LANES}
        templates = [calibrate(screen) for screen in screens.values()]
        assert templates[0] == templates[1] == templates[2]
        shop = stack.enter_context(lab.shop())
        records = []
        if "--smoke" in sys.argv:
            cases = [("phase", 3)]
        elif "--controls" in sys.argv:
            cases = [
                (s, 2) for s in ("cancel", "fee", "stock", "lower", "hide", "remove")
            ]
        else:
            cases = [("phase", k) for k in range(1, 24, 2)]
        for case, phase in cases:
            with ExitStack() as trial_stack:
                records.append(trial(trial_stack, shop, screens, case, phase))
        print(
            json.dumps(
                {
                    "templates": templates[0],
                    "pixels": screens["fixed"].templates,
                    "records": records,
                    "versions": shop[0]("versions"),
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()

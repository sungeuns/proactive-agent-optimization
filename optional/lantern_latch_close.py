"""Measure stale pixels after a real manager save, including collateral cancellation."""

import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import lantern_latch_run as run
from .lantern_latch_run import (
    COUNT,
    FOCUS,
    PANELS,
    ROOT,
    base,
    command,
    lab,
    need,
    now,
    prev,
    recorded,
    route,
    sprint,
    worker,
    wp,
)

ARMS = ("timeout", "all", "read", "scope")
CHANGES = (
    ("raise", {"single": 5001}),
    ("lower", {"single": 3000}),
    ("elsewhere", {"base": 4000}),
    ("threshold", {"free": 95000}),
    ("move", {"code": "63001"}),
    ("boundary", {"pattern": "63119...63126"}),
)


def configs(i):
    initial = {"single": 4000, "prefix": 9100 + i}
    return lab.frame(**initial), lab.frame(**(initial | CHANGES[i % len(CHANGES)][1]))


def sources():
    return run.sources() | {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "optional/lantern_latch_close.php",
            "optional/lantern_latch_close.py",
            "research/lantern-latch-close-plan.ko.md",
        )
    }


def setup(site):
    source = (ROOT / "optional/lantern_route.php").read_text()
    before = "require_once __DIR__.'/woo/patch.php';"
    need(source.count(before) == 1)
    helper = ROOT / "optional/woo/patch.php"
    hook = Path(__file__).with_suffix(".php")
    need(all("'" not in str(p) and p.resolve() == p for p in (helper, hook)))
    target = site.dir / "observe.php"
    with target.open("x") as file:
        file.write(
            source.replace(before, f"require_once '{helper}';\nrequire_once '{hook}';")
        )
    return target


def change(site, file, i, config):
    with patch.dict(site.env, OW_LATCH_HINT=f"note-{i}"):
        return route.tap.peak.decode(site.run(file, body=config))


def selection(raw, expected):
    # No untrusted signal can grant display or extend the original timer.
    try:
        need(len(raw) <= 1024)
        token, targets = route.tap.peak.decode(raw)
        need(
            expected
            and token == expected
            and type(targets) is list
            and 0 < len(targets) <= 12
        )
        need(
            all(
                type(t) is str and re.fullmatch("flat_rate:[1-9][0-9]{0,11}", t)
                for t in targets
            )
        )
        need(sorted(set(targets)) == targets)
        return targets
    except (ValueError, TypeError, RecursionError):
        return []


def observe(site, proc, screens, sock, reader, file, i, pool):
    first, second = configs(i)
    before = recorded(lab.edit, site, first)
    need(sock.recv(16) == b"tap")
    proof = recorded(proc.carts, [FOCUS], standalone=True)
    initial, until, signal, _ = route.read(proc)
    sample = proof[1][0]
    rate = sample["cart"]["packages"][0]["rates"][0]["rate_id"]
    amount = sample["cart"]["totals"]["total_price"]
    expires = min(sample["at"] + 2000, until * 1000)
    need(amount == "99000" and all(s.state() == "blank" for s in screens))
    arms = {}
    handles = {}
    for j, s in enumerate(screens):
        arm = ARMS[(i + j) % 4]
        arms[arm] = {"screen": j, "sent": now(), "samples": []}
        handles[arm] = s.send(amount, timeout=1100)

    def close(name):
        item = arms[name]
        item["close"] = recorded(screens[item["screen"]].close, handles[name])

    future = scan = None
    pulse = None
    start = now()
    need(start + 1300 < expires)
    sock.setblocking(False)
    while now() < start + 1275:
        for arm in arms.values():
            arm["samples"].append([now(), screens[arm["screen"]].state(), now()])
        if (
            future is None
            and now() > start + 50
            and all(x["samples"][-1][1] == amount for x in arms.values())
        ):
            future = pool.submit(recorded, change, site, file, i, second)
        if future and pulse is None:
            try:
                part = sock.recv(16)
            except BlockingIOError:
                part = None
            if part is not None:
                need(part == b"tap")
                pulse = now()
                scan = pool.submit(recorded, route.read, proc)
                close("all")
                note = site.dir / f"note-{i}"
                try:
                    choices = selection(note.read_bytes(), signal[1])
                except OSError:
                    choices = []
                if not choices or rate in choices:
                    close("scope")
        if scan is not None and scan.done():
            snapshot = scan.result()
            state, limit, version, sql = snapshot[1]
            need(version[0] == signal[1] and limit == until)
            zid = route.locate(route.partition(state), FOCUS)
            if route.prices(state)[zid] != int(amount):
                close("read")
            scan = None
        time.sleep(0.004)
    sock.settimeout(2)
    need(pulse and scan is None and all(s.state() == "blank" for s in screens))
    edit = future.result(timeout=3)
    truth = recorded(reader.call, FOCUS)
    print(i, choices, edit[1]["done"], pulse, flush=True)
    return {
        "before": before,
        "initial": initial,
        "proof": proof,
        "arms": arms,
        "edit": edit,
        "pulse": pulse,
        "choices": choices,
        "truth": truth,
        "read": [snapshot[0], state, snapshot[2]],
        "sql": sql,
        "expires": expires,
    }


def measure():
    sig = sources()
    with (
        lab.isolated() as site,
        worker(site) as proc,
        route.tap.listen(site.dir) as sock,
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ThreadPoolExecutor(2) as pool,
        ExitStack() as stack,
    ):
        sock.settimeout(2)
        reader = route.Reader([*site.php, wp.PHAR], site.site, site.env, 10, "LOC01")
        screens = [stack.enter_context(base.display.desktop()) for _ in ARMS]
        for screen in screens:
            prev.calibrate(screen)
        file = setup(site)
        data = {
            "sources": sig,
            "store": site.initial,
            "before": command(site, COUNT),
            "templates": [s.templates for s in screens],
        }
        data["cases"] = [
            observe(site, proc, screens, sock, reader, file, i, pool)
            for i in range(2 * len(CHANGES))
        ]
        data["after"] = command(site, COUNT)
        need(data["before"] == data["after"] and sources() == sig)
        return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())

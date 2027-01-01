"""Recover a missed, still-live alert in a fresh isolated WooCommerce store."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from itertools import groupby
from unittest.mock import patch

from tools import lantern_latch_recover as finder

from . import lantern_latch_run as run
from . import lantern_latch_wire as wire
from .lantern_latch_run import (
    CAP,
    COUNT,
    FOCUS,
    PANELS,
    ROOT,
    SLOT,
    base,
    command,
    lab,
    merchant,
    need,
    now,
    prev,
    recorded,
    route,
    seller,
    sprint,
    warm,
    worker,
    wp,
)

ARMS = ("snapshot", "last_pair", "peaks", "html")
CASES = (
    ("first", (7000, 4000)),
    ("deeper", (7000, 5000, 4000)),
    ("return", (4000, 5001, 4000)),
    ("new", (4000, 5001, 3000)),
    ("up_after", (4000, 5001, 3000, 5000)),
    ("down_after", (4000, 5001, 5000, 4000)),
    ("inside", (4000, 5000, 4000)),
    ("ended", (7000, 4000, 5001)),
    ("other", (4000, 4000)),
    ("withdraw", (4000, 5001, 4000)),
)


def schedule(i):
    return [
        lab.frame(
            single=fee, prefix=9100 + 10 * i + j, base=7500 if i == 8 and j else 7000
        )
        for j, fee in enumerate(CASES[i][1])
    ]


def sources():
    return (
        run.sources()
        | wire.sources()
        | {
            name: base.digest((ROOT / name).read_bytes())
            for name in (
                "research/lantern-latch-gap-plan.ko.md",
                "tools/lantern_latch_recover.py",
                "optional/lantern_latch_gap.py",
            )
        }
    )


def payload(steps):
    result = None
    for event in steps:
        packet = event["full"][1][0]
        result = wire.resume.advance(
            result, wire.seller.advisory(packet["state"], packet["seq"])
        )
    return {"/peaks": wire.f.encode(result), "/html": wire.resume.page(result)}


def connecting(server, pool, steps):
    packets = [s["full"][1][0] for s in steps]
    start = seller.head(packets[0])
    current = seller.head(packets[-1])
    bodies = payload(steps)
    server.log = {}
    server.jobs = {k: (0, True, 25, v) for k, v in bodies.items()}
    server.started = now()
    jobs = {k: pool.submit(wire.fetch, server.server_port, k) for k in bodies}
    output = {}
    for k, task in jobs.items():
        begin, body, end = task.result()
        need(body == bodies[k])
        found = finder.candidate(wire.resume.read(body), start, FOCUS, CAP, current)
        output[k] = [begin, *server.log[k], end, len(body), base.digest(body), found]
    return output


def controls(states):
    amounts = [route.prices(s)[route.locate(route.partition(s), FOCUS)] for s in states]
    changes = [a for a, _ in groupby(amounts)]
    current = amounts[-1]
    known = current <= CAP < amounts[0]
    extra = len(changes) > 1 and current <= CAP < changes[-2]
    return [current if known else None, current if known or extra else None]


def display(screens, i, values, deadline, checked):
    need(all(s.state() == "blank" for s in screens))
    start = now()
    need(start + 715 < deadline and checked <= start < checked + 350)
    arms = {}
    for j, s in enumerate(screens):
        name = ARMS[(i + j) % 4]
        value = values[name]
        arms[name] = {"screen": j, "sent": now(), "samples": [], "amount": value}
        if value is not None:
            need(now() < checked + 350 and now() + 690 < deadline)
            s.send(str(value), timeout=625)
    while True:
        t = now()
        for arm in arms.values():
            screen = screens[arm["screen"]]
            arm["samples"].append([now(), screen.state(), now()])
        if t >= deadline + 100:
            break
        time.sleep(0.012)
    return {"start": start, "arms": arms}


def exercise(site, proc, host, screens, server):
    reader = route.Reader([*site.php, wp.PHAR], site.site, site.env, 10, "LOC01")
    path = site.dir / "gap.sqlite"
    rows = []
    with route.tap.listen(site.dir) as sock, ThreadPoolExecutor(4) as pool:
        sock.settimeout(2)
        for i, (name, _) in enumerate(CASES):
            row = {"case": name, "steps": []}
            packets = []
            configs = schedule(i)
            for j, config in enumerate(configs):
                edit = recorded(lab.edit, site, config)
                need(sock.recv(16) == b"tap")
                if j == len(configs) - 1:
                    oracle = pool.submit(recorded, reader.call, FOCUS)
                full = recorded(sprint.publish, proc, path, reader)
                packet, meta = full[1]
                packets.append(packet)
                notice = recorded(seller.ingest, site.dir, packet)
                if i == j == 0:
                    watch = {"slot": SLOT, "code": FOCUS, "cap": CAP}
                    row["init"] = recorded(
                        host.call, "init", seller.head(packet) | {"watches": [watch]}
                    )
                if name == "withdraw" and j == 1:
                    row["withdraw"] = recorded(host.call, "withdraw", {"slot": SLOT})
                row["steps"].append({"edit": edit, "full": full, "notice": notice})
            row["requests"] = connecting(server, pool, row["steps"])
            index = row["requests"]["/peaks"][-1]
            need(index == row["requests"]["/html"][-1])
            check_args = (site, proc, path, packet, meta["until"])
            simple, pair = controls([p["state"] for p in packets])
            row["cart"] = oracle.result(timeout=4)
            if index is not None:
                j = index - packets[0]["seq"]
                event = row["steps"][j]["notice"][1]
                need(index == event["seq"] and 0 < j < len(packets))
                row["accept"] = recorded(host.call, "accept", event)
                need(row["accept"][1]["status"] == "stored")
                suffix = packets[j - 1 :]
                msg, _, zones = merchant.prepare(suffix, now())
                need(event == msg)
                carts = row["checks"] = recorded(
                    proc.carts, list(zones.values()), standalone=True
                )
                row["before"] = recorded(run.current, *check_args)
                need(row["before"][1]["agrees"])
                row["issued"] = recorded(merchant.authorize, suffix, carts[1], now())
                proof = row["issued"][1]
                req = {
                    "take_once": True,
                    "head": seller.latest(site.dir),
                    "proof": proof,
                }
                row["host"] = recorded(host.call, "pending", req)
                row["again"] = recorded(host.call, "pending", req)
                need(not row["again"][1]["ready"])
                chosen = row["host"][1]["ready"]
                amount = chosen[0]["sample_krw"] if chosen else None
                checked, deadline = proof["checked"], proof["expires"]
            else:
                amount = None
            row["final"] = recorded(run.current, *check_args)
            need(row["final"][1]["agrees"])
            if index is None:
                need(simple is None and pair is None)
                checked = now()
                deadline = checked + 910
            if name == "withdraw":
                simple = pair = None
            values = dict(zip(ARMS, (simple, pair, amount, amount), strict=True))
            row["display"] = display(screens, i, values, deadline, checked)
            rows.append(row)
            print(name, values, deadline - row["display"]["start"], flush=True)
    return rows


def measure():
    sig = sources()
    with (
        patch.object(warm, "STREAM", ROOT / "tools/lantern_latch.py"),
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
        wire.relay() as server,
    ):
        screens = [stack.enter_context(base.display.desktop()) for _ in ARMS]
        for screen in screens:
            prev.calibrate(screen)
        with lab.isolated() as site, worker(site) as proc, warm.host() as host:
            data = {
                "sources": sig,
                "store": site.initial,
                "activation": site.activation,
                "templates": [s.templates for s in screens],
                "runtime": host.versions(),
                "before": command(site, COUNT),
            }
            data["rows"] = exercise(site, proc, host, screens, server)
            data["after"] = command(site, COUNT)
            need(data["before"] == data["after"] and sig == sources())
    with (
        lab.isolated() as ref,
        patch.object(run, "CASES", CASES),
        patch.object(run, "schedule", schedule),
    ):
        data["reference_before"] = command(ref, COUNT)
        need(
            ref.initial == data["store"] and data["before"] == data["reference_before"]
        )
        data["reference"] = run.reference_pass(ref)
        data["reference_after"] = command(ref, COUNT)
        need(data["reference_before"] == data["reference_after"] and sig == sources())
    return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())

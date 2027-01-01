"""Fresh WooCommerce edits and isolated, interruptible desktop handoffs."""

import platform
import select
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from unittest.mock import patch

from . import lantern_latch_return as prior
from .lantern_latch_return import (
    COUNT,
    FOCUS,
    PANELS,
    ROOT,
    base,
    command,
    f,
    follow,
    lab,
    merchant,
    need,
    now,
    prev,
    recorded,
    route,
    run,
    seller,
    sprint,
    worker,
    wp,
)

ARMS = ("once", "after", "owner_once", "owner_after")
CASES = (
    "normal",
    "caller_before",
    "caller_after",
    "caller_done",
    "owner_before",
    "owner_after",
    "withdraw",
    "expired",
) * 2


def schedule(i):
    return [
        lab.frame(single=fee, prefix=9100 + 10 * i + j)
        for j, fee in enumerate((7000, 4000))
    ]


def sources():
    return prior.sources() | {
        path: base.digest((ROOT / path).read_bytes())
        for path in (
            "research/lantern-latch-receipt-plan.ko.md",
            "optional/lantern_latch_receipt_run.py",
            "optional/lantern_latch_receipt_worker.py",
            "tools/lantern_latch_receipt.py",
        )
    }


def until(deadline):
    time.sleep(max(0, deadline - now()) / 1000)


def monitor(devices, samples, started, done):
    while True:
        for arm, (_, screen, _) in devices.items():
            samples[arm].append(recorded(screen.state))
        started.set()
        if done.wait(0.010):
            break
    for arm, (_, screen, _) in devices.items():
        samples[arm].append(recorded(screen.state))


def launch(stack, devices):
    jobs = {}
    script = Path(__file__).with_name("lantern_latch_receipt_worker.py")
    for arm, (path, screen, index) in devices.items():
        pid = screen.processes[2].pid
        process = stack.enter_context(
            subprocess.Popen(
                [sys.executable, "-I", "-B", str(script), str(path), arm, str(pid)],
                env=screen.env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        )
        stack.callback(process.kill)
        jobs[arm] = {"screen": index, "process": process}
    for entry in jobs.values():
        proc = entry["process"]
        need(select.select([proc.stdout], [], [], 5)[0])
        line = proc.stdout.readline(512)
        if not line:
            raise RuntimeError(proc.stderr.read(1024))
        entry["ready"] = f.parse(line)
        need(entry["ready"]["renderer"] == proc.pid)
    return jobs


def submit(entry, payload):
    proc = entry.pop("process")
    start = now()
    out, error = proc.communicate(input=payload, timeout=5)
    end = now()
    if error or proc.returncode not in (0, 71, 72, 73):
        raise RuntimeError(proc.returncode, error[:1500])
    trace = [f.parse(line) for line in out.splitlines()]
    return entry | {"start": start, "trace": trace, "exit": proc.returncode, "end": end}


def display(row, pool, stack, devices, first, site, proc, path, packets, meta):
    name = row["case"]
    rounds = row["rounds"] = []
    samples = row["samples"] = {arm: [] for arm in ARMS}
    event = row["steps"][-1]["notice"][1]
    current = (site, proc, path, packets[-1], meta["until"])
    last, req = 0, None
    started, done = Event(), Event()
    task = pool.submit(monitor, devices, samples, started, done)
    try:
        need(started.wait(2))
        for index in range(2):
            data = {}
            jobs = first
            if index:
                jobs = launch(stack, devices)
                # Overlap the second fresh cart check with the first display.
                until(last + 490)
            if not (index and name == "expired"):
                msg, _, zones = merchant.prepare(packets, now())
                need(msg == event)
                checks = data["checks"] = recorded(
                    proc.carts, list(zones.values()), standalone=True
                )
                data["before"] = recorded(run.current, *current)
                need(data["before"][1]["agrees"])
                issued = data["issued"] = recorded(
                    merchant.authorize, packets, checks[1], now()
                )
                req = {
                    "take_once": True,
                    "head": seller.latest(site.dir),
                    "proof": issued[1],
                }
                if index:
                    until(last + 674)
                data["final"] = recorded(run.current, *current)
                need(data["final"][1]["agrees"])
            if index:
                until(last + 745)
            if name == "expired":
                until(event["expires"] + 10)
            fault = (
                "none" if index or name in ("normal", "expired", "withdraw") else name
            )
            payload = (
                f.encode({"notice": event, "request": req, "fault": fault}) + b"\n"
            )
            futures = {
                arm: pool.submit(submit, job, payload) for arm, job in jobs.items()
            }
            data["arms"] = {k: v.result() for k, v in futures.items()}
            last = max(v["start"] for v in data["arms"].values())
            rounds.append(data)
        until(max(last + 770, event["expires"] + 125))
    finally:
        done.set()
        task.result(timeout=3)
    print(
        name,
        [
            event["expires"] - max(v["start"] for v in r["arms"].values())
            for r in rounds
        ],
        flush=True,
    )


def exercise(site, proc, screens):
    reader = route.Reader([*site.php, wp.PHAR], site.site, site.env, 10, "LOC01")
    path = site.dir / "receipt.sqlite"
    rows = []
    with route.tap.listen(site.dir) as sock, ThreadPoolExecutor(6) as pool:
        sock.settimeout(2)
        for i, name in enumerate(CASES):
            devices = {}
            for j, arm in enumerate(ARMS):
                index = (i + j) % 4
                devices[arm] = (
                    site.dir / f"device-{i}-{arm}.sqlite",
                    screens[index],
                    index,
                )
            row = {"case": name, "steps": []}
            packets = []
            with ExitStack() as stack:
                first = launch(stack, devices)
                for j, config in enumerate(schedule(i)):
                    edit = recorded(lab.edit, site, config)
                    need(sock.recv(16) == b"tap")
                    if j:
                        oracle = pool.submit(recorded, reader.call, FOCUS)
                    full = recorded(sprint.publish, proc, path, reader)
                    packet, meta = full[1]
                    packets.append(packet)
                    notice = recorded(seller.ingest, site.dir, packet)
                    row["steps"].append({"edit": edit, "full": full, "notice": notice})
                    seq = packet["seq"]
                    op = "sync" if j else "init"
                    data = (
                        {"expected": seq} if j else prior.settings("json_history", seq)
                    )
                    body = prior.payload(row["steps"])["json_history"]
                    row[op] = {
                        k: recorded(follow.handle, d[0], op, data, body)
                        for k, d in devices.items()
                    }
                if name == "withdraw":
                    row["withdraw"] = {
                        k: recorded(follow.handle, d[0], "withdraw", {})
                        for k, d in devices.items()
                    }
                display(
                    row, pool, stack, devices, first, site, proc, path, packets, meta
                )
                row["cart"] = oracle.result(timeout=4)
                rows.append(row)
    return rows


def measure():
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
    ):
        screens = [stack.enter_context(base.display.desktop()) for _ in ARMS]
        for screen in screens:
            prev.calibrate(screen)
        with lab.isolated() as site, worker(site) as proc:
            data = {
                "sources": sig,
                "store": site.initial,
                "activation": site.activation,
                "templates": [s.templates for s in screens],
                "runtime": {
                    "python": platform.python_version(),
                    "sqlite": sqlite3.sqlite_version,
                    "device": "python -I -B",
                },
                "before": command(site, COUNT),
            }
            data["rows"] = exercise(site, proc, screens)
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

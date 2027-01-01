"""Same guest cart, four device policies. Private WooCommerce and Xvfb only."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Thread

from tools import handoff_kit, notice, notice_owner, notice_window
from tools.notice import c, h, require

from . import select_live as f

ROOT = handoff_kit.ROOT
OUT = ROOT / "results/notice-live.json"
A = (2200, 0, 0)
NONE = (0, 0, 0)
ALL = (2200, 2200, 2200)
CASES = {
    "steady": (NONE, NONE),
    "urgent": (NONE, NONE),
    "raise": (NONE, A),
    "waive": (A, NONE),
    "block": (NONE, ALL),
    "open": (ALL, NONE),
    "lower": (NONE, (0, 0, 2200)),
    "cancel": (NONE, NONE),
    "visible": (NONE, A),
    "lost-open": (NONE, A),
    "lost-end": (NONE, A),
    "reorder": (NONE, A),
}
ADD = {
    "slow": (NONE, A),
    "silent": (NONE, A),
    "undo": (NONE, NONE),
    "middle": (NONE, A),
    "edge": (NONE, NONE),
    "orphan": (NONE, NONE),
}
MODES = notice.MODES
FAST = ("steady", "raise", "waive", "block", "open", "lower", "visible", "lost-open")
now, wait = c.millis, f.prior.wait


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def trial(folder, home, case, mode, link, audit, screen, assign, cart, policy, fast):
    before, after = (CASES | ADD)[case]
    row = {"case": case, "mode": mode, "events": [], "gates": []}

    def sums():
        return [cart(f"cart:{i}")["total"] for i in (10, 11, 12)]

    require(assign(list(before)) == list(before))
    row["before"] = sums()
    audit.rows.clear()
    series = []
    done = Event()

    def send(alert, duration):
        require(alert["total"] == 100000)
        row["sent"] = now()
        return screen.send("bouquet_" + alert["sku"][-1], timeout=duration)

    def close(handle):
        screen.close(handle)
        row["closed"] = now()

    display = f.prior.b.Display(send, close)
    gate = (notice_window.Window if mode in ("pace", "room") else notice.Gate)(
        policy["watch"], display, mode
    )

    def observe():
        wall, mono = now(), f.prior.lab.x.ms()
        while not done.is_set():
            f.prior.lab.observe([screen], [series], row["start"])
            gate.poll()
            done.wait(0.009)
        f.prior.lab.check_drift(wall, mono)

    def merchant():
        if case in ("steady", "urgent", "edge"):
            return
        lead = row["origin"] + (1400 if case in ("visible", "undo") else 0)
        wait(lead)
        items = [
            10 + i for i, (a, b) in enumerate(zip(before, after, strict=True)) if a != b
        ] or [10]
        deliveries = []

        def publish(packet):
            edit, phase = notice.Edit.read(packet)
            ignored = (
                mode == "plain"
                or (
                    phase == "opening"
                    and (mode not in ("notice", "room") or case == "lost-open")
                )
                or (phase != "opening" and case in ("lost-end", "orphan"))
                or case == "silent"
            )
            record = {
                "phase": phase,
                "items": list(edit.items),
                "sent": now(),
                "size": len(packet),
                "received": None,
            }
            row["events"].append(record)
            if ignored:
                return

            def receive():
                hold = (
                    (850 if case == "reorder" else 0)
                    if phase == "opening"
                    else (0 if fast else 100)
                )
                wait(record["sent"] + hold)
                record["received"] = now()
                gate.receive(packet)

            deliveries.append(pool.submit(receive))

        def save():
            wait(lead + (760 if case in ("slow", "silent") else 240))
            row["save"] = [now()]
            result = assign(list(after))
            row["save"].append(now())
            require(result == list(after))
            return before != after

        notice.publish(items, publish, save)
        for job in deliveries:
            job.result(8)

    def window():
        row["origin"] = now()
        opened = row["origin"] + 100
        row["until"] = opened + {"urgent": 600, "edge": 1200, "middle": 950}.get(
            case, 1600
        )
        jobs.append(pool.submit(merchant))
        return opened, row["until"]

    jobs = []
    with ThreadPoolExecutor(4) as pool:
        row["start"] = now()
        thread = Thread(target=observe, daemon=True)
        thread.start()
        try:
            time.sleep(0.075)
            with subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    f.BOOT,
                    link[0],
                    folder / "watch.zip",
                    "tick",
                    home,
                ],
                env={
                    "HOME": str(folder),
                    "SSL_CERT_FILE": link[1],
                    "PATH": os.defpath,
                    "LANG": "C.UTF-8",
                },
                cwd=folder,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as proc:
                try:
                    result = notice_owner.collect(
                        proc, gate, window, trace=row["gates"]
                    )
                except ValueError:
                    require(
                        proc.returncode == 2
                        and proc.stderr.read().startswith(b"No confirmed alert.")
                    )
                    result = {
                        "state": "rejected",
                        "alerts": [],
                        "hide": [],
                        "next": None,
                    }
            row["result"] = result
            row["answered"] = now()
            require(len(jobs) == 1)
            wait(row["answered"] + (0 if fast else 150))
            row["attempt"] = now()
            row["delivered"] = gate.deliver(result)
            jobs[0].result(timeout=8)
            if row["delivered"]:
                stop = row["sent"] + 3310
                while now() < stop and "closed" not in row:
                    time.sleep(0.01)
            time.sleep(0.12)
            row["dismissed"] = now()
            gate.stop()
            time.sleep(0.22)
            require(thread.is_alive())
        finally:
            done.set()
            thread.join(2)
            gate.stop()
    row["frames"] = f.prior.lab.encode(series)
    row["traffic"] = audit.rows.copy()
    row["restart"] = f.invoke("tick", home, folder / "watch.zip", link)
    require(row["restart"]["state"] == "done")
    require(f.invoke("stop", home, folder / "watch.zip", link)["state"] == "stopped")
    require(not audit.failed and audit.rows == row["traffic"])
    row["actual"] = sums()
    return row


def run(fast=False, window=False):
    progress = (
        ROOT
        / "artifacts"
        / ("notice-fast-progress.json" if fast else "notice-progress.json")
    )
    modes = ("after", "notice") if fast else MODES
    if window:
        modes = ("pace", "room")
        progress = ROOT / "artifacts/notice-window-progress.json"
    n = len(modes)
    code = handoff_kit.package()
    require(
        digest(code)
        == json.loads((ROOT / "results/handoff-release.json").read_bytes())["launcher"]
    )
    report = {
        "handoff": digest(code),
        "host": {
            mod.__name__: digest(Path(mod.__file__).read_bytes())
            for mod in (
                (notice, notice_owner, notice_window)
                if window
                else (notice, notice_owner)
            )
        },
        "batches": [],
    }
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        f.s.merchant("select") as (cart, change, assign, endpoint, _),
        f.s.relay(endpoint) as (link, audit),
        f.desktop() as screen,
    ):
        root = Path(tmp)
        (root / "watch.zip").write_bytes(code)
        report["calibration"] = {v: k for k, v in screen.templates.items()}
        for offset in (0, 6, 12) if window else (0,) if fast else (0, 6):
            change([[i, None, None, None] for i in (10, 11, 12)])
            epoch = int(time.time())
            policy = f.s.field.lab.grant(epoch * 1000, "plain")
            policy.update(times=[epoch + 10], until=epoch + 244, lead=7)
            queue = []
            for i in range(offset, offset + (len(FAST) if fast else 6)):
                key = (FAST if fast else list(CASES | ADD))[i]
                for mode in modes[i % n :] + modes[: i % n]:
                    home = root / (key + "-" + mode)
                    h.begin(home, policy, "address")
                    queue.append((home, key, mode))
            wait((epoch + 7) * 1000)
            sale = int(time.time())
            require(sale <= epoch + 9)
            edits = change([[i, sale, epoch + 241, 97500] for i in (10, 11, 12)])
            batch = {"epoch": epoch, "edits": edits, "rows": []}
            report["batches"].append(batch)
            wait((epoch + 10) * 1000)
            for home, case, mode in queue:
                row = trial(
                    root,
                    home,
                    case,
                    mode,
                    link,
                    audit,
                    screen,
                    assign,
                    cart,
                    policy,
                    fast,
                )
                batch["rows"].append(row)
                print(
                    case,
                    mode,
                    row["result"]["state"],
                    row["frames"]["states"],
                    flush=True,
                )
                progress.write_bytes(c.compact(report))
            require(now() < (epoch + 233) * 1000)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    options = cli.add_mutually_exclusive_group()
    options.add_argument("--fast", action="store_true")
    options.add_argument("--window", action="store_true")
    args = cli.parse_args()
    fast = args.fast
    destination = OUT.with_name("notice-fast.json") if fast else OUT
    if args.window:
        destination = OUT.with_name("notice-window.json")
    raw = c.compact(run(fast, args.window))
    require(all(x not in raw for x in (b"Cart-Token", b"X-OfferWatch-", b'"04524"')))
    destination.write_bytes(raw + b"\n")

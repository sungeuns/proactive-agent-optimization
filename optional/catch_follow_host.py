"""Measure the Catch archive through explicit, offline OpenClaw exec calls."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from tools.sale_times import require, unique

from . import catch_kit as kit
from . import lantern_flash_host as host
from .lantern_latch_pulse_gap_fit_host import runtime
from .lantern_latch_pulse_relay_host import canonical

WORKER = Path(__file__).resolve().with_suffix(".cjs")
PLAN = kit.ROOT / "research/catch-follow-host-plan.ko.md"
FILE = kit.ROOT / "results/measured/catch-follow-host.json"
PLAN_SHA = "b1df5b298dd2dd22d9734cbc0e170f7be28570d14af780c306f299432bab077d"
PIN = "483a7ac14901033d1d13d3e78e6349add030b558edcf6523b09c9e45ca8b5af3"
SHEETS = ("start.jsonl", "full.jsonl")


def sources(raw):
    return {
        "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "worker": hashlib.sha256(WORKER.read_bytes()).hexdigest(),
        "runtime": runtime(raw),
    }


def sandbox(bundle, files):
    """Use the original sandbox. Add only this role's read-only inputs."""
    command = host._sandbox()
    worker, cli = command.index(host.WORKER), command.index(host.CLI)
    require(command[worker - 1] == command[cli - 1] == "--ro-bind")
    require(command[worker + 1] == "/lab/worker.cjs")
    require(command[cli + 1] == "/tmp/workspace/tools/lantern_flash.py")
    require(files in ((), (*SHEETS, "private.json")))
    command[worker] = WORKER
    command[cli : cli + 2] = [bundle, "/tmp/workspace/" + kit.KIT.name]
    for name in files:
        i = command.index("--remount-ro")
        command[i:i] = ["--ro-bind", bundle.parent / name, "/lab/" + name]
    for path in (bundle, WORKER, *(bundle.parent / name for name in files)):
        require(path.resolve(strict=True) == path and path.is_file())
    return command


def invoke(bundle, files=()):
    run = subprocess.run(
        sandbox(bundle, files),
        env={},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        timeout=90,
        check=True,
    )
    doc = json.loads(run.stdout, object_pairs_hook=unique)
    require(canonical(doc["host"]) == canonical(host.versions()))
    return doc


def expected(hours):
    """Independent wire oracle for the two-item synthetic shop."""
    changes = {
        0: [["BOOK", 98000], ["NOTE", 80000]],
        1: [["NOTE", 81000]],
        166: [["BOOK", 120000]],
        167: [["BOOK", 98000]],
    }
    body = bytearray()
    base = 0
    for hour in range(hours):
        end = 100 + 3600 * hour
        edits = [[end, changes[hour]]] if hour in changes else []
        body.extend(canonical(["OfferWatch-Pages-1", "Store", base, end, edits]))
        base = end
    return bytes(body)


def reader(status):
    return [
        {"stage": stage, "code": 2 if value == "hold" else 0, "status": value}
        for stage, value in (
            ("init", "stored"),
            ("initial_status", "empty"),
            ("wrong_time", "hold"),
            ("old_prefix", "hold"),
            ("changed_history", "hold"),
            ("missing_page", "hold"),
            ("sync", "stored"),
            ("status", status),
            ("retry", "replay"),
            ("rewind", "hold"),
            ("peek", status),
            ("take", status),
            ("retry_after_take", "replay"),
            ("second_take", "empty"),
            ("after_take", "empty"),
            ("withdraw", "withdrawn"),
            ("after_withdraw", "withdrawn"),
        )
    ]


def check(doc, raw=None):
    require(doc["sources"]["plan"] == PLAN_SHA)
    want = {
        "sources": sources(kit.build() if raw is None else raw),
        "host": host.versions(),
        "seller": [4, 168],
        "readers": [reader("review"), reader("empty")],
        "command_count": 36,
        "observations": 168,
        "additional_observations": 164,
        "redacted_status_calls": 6,
        "private_reviews_taken": 1,
        "unchanged_on_hold": 10,
        "scheduled": False,
        "sent": False,
        "may_display": False,
    }
    require(canonical(doc) == canonical(want))
    return doc


def measure():
    raw = kit.build()
    sig = sources(raw)
    require(sig["plan"] == PLAN_SHA)
    with tempfile.TemporaryDirectory() as folder:
        bundle = Path(folder).resolve() / kit.KIT.name
        bundle.write_bytes(raw)
        sale = invoke(bundle)
        require(set(sale) == {"host", "feeds", "calls"})
        feeds = [text.encode("ascii") for text in sale["feeds"]]
        require(feeds == [expected(4), expected(168)])
        require(feeds[1].startswith(feeds[0]))
        for name, data in zip(SHEETS, feeds, strict=True):
            (bundle.parent / name).write_bytes(data)

        # Only public bytes cross from the seller to each new device.
        devices = []
        for cap in (100000, 95000):
            watch = {"series": "Store", "sku": "BOOK", "cap": cap, "stop": 700000}
            cfg = bundle.parent / "private.json"
            cfg.write_bytes(canonical(watch))
            cfg.chmod(0o600)
            device = invoke(bundle, (*SHEETS, cfg.name))
            require(set(device) == {"host", "rows", "calls", "redacted", "unchanged"})
            devices.append(device)

    rows = [device["rows"] for device in devices]
    hours = [feed.count(b"\n") for feed in feeds]
    return check(
        {
            "sources": sig,
            "host": sale["host"],
            "seller": hours,
            "readers": rows,
            "command_count": sale["calls"] + sum(d["calls"] for d in devices),
            "observations": hours[-1],
            "additional_observations": hours[-1] - hours[0],
            "redacted_status_calls": sum(d["redacted"] for d in devices),
            "private_reviews_taken": sum(
                r["stage"] in ("take", "second_take") and r["status"] == "review"
                for seq in rows
                for r in seq
            ),
            "unchanged_on_hold": sum(d["unchanged"] for d in devices),
            "scheduled": False,
            "sent": False,
            "may_display": False,
        },
        raw,
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == canonical(doc))
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as output:
            output.write(canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(canonical(measure()) == canonical(data))
    print(data["command_count"], "isolated calls")

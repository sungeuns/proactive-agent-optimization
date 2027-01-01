"""Paired origin and device validation on the same long HTTPS journal."""

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_sync_client as client
from tools import offerwatch_catch_sync_lab as lab
from tools.sale_times import unique

from . import catch_sync_checkpoint as checkpoint
from . import catch_sync_transfer as transfer
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-sync-repeat-plan.ko.md"
FILE = ROOT / "results/measured/catch-sync-repeat.json"
PLAN_SHA = "95ec1399b91f8f36957cc91e7f456e07538fed18e4101ae5808574435736b1ae"
PIN = "612e7bd3c1208d5ac62f0e2af6f04beacf0a0df291e59b2da74775803671e4b2"
SERIES = transfer.SERIES
STOCK = client.wake.source.metadata
ARMS = ("stock", "checkpoint")
ROLES = ("store", "device")
PHASES = ("first", "same", "single", "gap", "restart")
DEADLINE_US = 1_370_000


def sources():
    prior = transfer.read()
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "transfer": transfer.PIN,
        "stress": prior["stress"]["sha256"],
        "checkpoint": digest(Path(checkpoint.__file__).read_bytes()),
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
    }


def events():
    for n in range(164, 169):
        yield 0, n, "first" if n == 164 else "single"
        yield 0, n, "same"
    yield 0, 168, "restart"
    yield 1, 164, "first"
    yield 1, 165, "single"
    yield 1, 168, "gap"


class Timed:
    """The lab has one WSGI thread plus this thread, and no other readers."""

    def __init__(self, arm):
        need(arm in ARMS)
        self.device = threading.get_ident()
        self.fn = {
            role: checkpoint.Checkpoint() if arm == "checkpoint" else STOCK
            for role in ROLES
        }
        self.reset()

    def reset(self):
        self.calls = {role: [] for role in ROLES}

    def __call__(self, raw, series):
        role = "device" if threading.get_ident() == self.device else "store"
        started = time.perf_counter_ns()
        try:
            return self.fn[role](raw, series)
        finally:
            self.calls[role].append(time.perf_counter_ns() - started)


def contact(folder):
    try:
        return client.sync(folder, lab=True)
    except client.FAIL:
        return {"status": "hold"}


def restarted(folder, arm):
    meter = Timed(arm)
    with patch.object(client.wake.source, "metadata", meter):
        receipt = contact(folder)
    need(not meter.calls["store"])
    return receipt, meter.calls["device"]


def trial(folder, arm, meter, restart):
    target = folder / client.COPY
    previous = target.stat() if target.exists() else None
    meter.reset()
    with patch.object(client.wake.source, "metadata", meter):
        start = time.perf_counter_ns()
        if restart:
            cmd = (
                "from optional.catch_sync_repeat import restarted; import json,sys; "
                "print(json.dumps(restarted(*sys.argv[1:])))"
            )
            raw = subprocess.check_output(
                [sys.executable, "-B", "-c", cmd, str(folder), arm],
                timeout=20,
                cwd=ROOT,
            )
            receipt, device_calls = json.loads(raw)
            need(not meter.calls["device"])
            meter.calls["device"] = device_calls
        else:
            receipt = contact(folder)
        elapsed = (time.perf_counter_ns() - start) // 1000
    need(client.wake.source.metadata is STOCK)
    stored = target.read_bytes() if target.exists() else b""
    same = bool(previous and stored and target.stat().st_ino == previous.st_ino)
    return {
        "us": elapsed,
        "calls_ns": meter.calls,
        "receipt": receipt,
        "kept_inode": same,
        "stored": digest(stored),
    }, stored


def inputs():
    data = transfer.stress_data()
    need(data.count(b"\n") == 168)
    offsets = {0: 0}
    cursor = 0
    for i in range(1, 169):
        cursor = data.index(b"\n", cursor) + 1
        if i >= 164:
            offsets[i] = cursor
    return data, offsets


def reference(data, offsets, n):
    body = data[: offsets[n]]
    return {
        "series": SERIES,
        "bytes": len(body),
        "lines": n,
        "end": transfer.START + n,
        "sha256": digest(body),
    }


def measure():
    data, offsets = inputs()
    result = {"sources": sources(), "zlib": zlib.ZLIB_RUNTIME_VERSION, "rows": []}
    for n in range(164, 169):
        exact(STOCK(data[: offsets[n]], SERIES), reference(data, offsets, n))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        path = root / "published.jsonl"
        with lab.host(SERIES, path) as origin:
            for i, (route, n, phase) in enumerate(events()):
                if phase == "first":
                    paths = {arm: root / f"{arm}-{route}" for arm in ARMS}
                    for folder in paths.values():
                        origin.trust(folder)
                if phase in ("first", "restart"):
                    meters = {arm: Timed(arm) for arm in ARMS}
                raw = data[: offsets[n]]
                path.write_bytes(raw)
                pair = {}
                for arm in ARMS[:: (-1 if i % 2 else 1)]:
                    row, stored = trial(
                        paths[arm], arm, meters[arm], phase == "restart"
                    )
                    if row["receipt"]["status"] != "hold":
                        need(stored == raw)
                    pair[arm] = row
                result["rows"].append(
                    {
                        "route": route,
                        "n": n,
                        "phase": phase,
                        "first": ARMS[i % 2],
                        "pair": pair,
                    }
                )
    result["summary"] = summary(result["rows"])
    return check(result)


def summarize(rows):
    successes = [r for r in rows if r["receipt"]["status"] != "hold"]
    return {
        "attempts": len(rows),
        "confirmed": len(successes),
        "under_1370ms": sum(r["us"] < DEADLINE_US for r in successes),
        "elapsed_us": sum(r["us"] for r in rows),
        "validation_ns": {
            role: sum(sum(r["calls_ns"][role]) for r in rows) for role in ROLES
        },
    }


def summary(rows):
    return {
        arm: {
            phase: summarize(
                [
                    row["pair"][arm]
                    for row in rows
                    if phase == "total" or row["phase"] == phase
                ]
            )
            for phase in (*PHASES, "total")
        }
        for arm in ARMS
    }


def verify_attempt(row, meta, old, data, native):
    info = row["receipt"]
    calls = row["calls_ns"]
    need(set(row) == {"us", "receipt", "calls_ns", "stored", "kept_inode"})
    need(type(row["us"]) is int and row["us"] > 0 and type(row["kept_inode"]) is bool)
    need(set(calls) == set(ROLES))
    for times in calls.values():
        need(type(times) is list and len(times) <= 1)
        need(all(type(t) is int and t > 0 for t in times))
    if info == {"status": "hold"}:
        need(row["stored"] in {old["sha256"], meta["sha256"]})
        return
    same = meta["sha256"] == old["sha256"]
    need(row["kept_inode"] == same and row["stored"] == meta["sha256"])
    need(all(len(t) == 1 for t in calls.values()))
    request = transfer.request_for(data[: old["bytes"]], "0" * 32)
    header = json.loads(request) | {
        "size": meta["bytes"],
        "end": meta["end"],
        "sha256": meta["sha256"],
    }
    size = info["received_bytes"]
    need(type(size) is int and size > 0)
    if native:
        suffix = data[old["bytes"] : meta["bytes"]]
        need(
            size
            == len(client.wake.encode(header)) + 1 + len(transfer.compressed(suffix))
        )
    exact(
        info,
        meta
        | {
            "status": "unchanged" if same else "synced",
            "request_bytes": len(request),
            "received_bytes": size,
        },
    )


def check(doc):
    exact(doc["sources"], sources())
    need(
        set(doc) == {"sources", "rows", "summary", "zlib"} and type(doc["zlib"]) is str
    )
    data, offsets = inputs()
    need(digest(data) == doc["sources"]["stress"])
    meta = {n: reference(data, offsets, n) for n in offsets}
    for i, (event, row) in enumerate(zip(events(), doc["rows"], strict=True)):
        route, n, phase = event
        pair = row["pair"]
        exact(
            row,
            {
                "route": route,
                "n": n,
                "phase": phase,
                "first": ARMS[i % 2],
                "pair": pair,
            },
        )
        need(set(pair) == set(ARMS))
        if phase == "first":
            prior = dict.fromkeys(ARMS, 0)
        if prior["stock"] == prior["checkpoint"] and all(
            x["receipt"]["status"] != "hold" for x in pair.values()
        ):
            exact(pair["stock"]["receipt"], pair["checkpoint"]["receipt"])
        for arm, r in pair.items():
            verify_attempt(
                r,
                meta[n],
                meta[prior[arm]],
                data,
                doc["zlib"] == zlib.ZLIB_RUNTIME_VERSION,
            )
            if r["stored"] == meta[n]["sha256"]:
                prior[arm] = n
    exact(doc["summary"], summary(doc["rows"]))
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--measure", action="store_true")
    options.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        record = measure()
        with FILE.open("xb") as out:
            out.write(canonical(record))
        print(digest(FILE.read_bytes()))
    else:
        record = read()
        if args.replay:
            record = measure()
    for phase in (*PHASES, "total"):
        print(
            phase,
            [
                (
                    arm,
                    record["summary"][arm][phase]["elapsed_us"],
                    record["summary"][arm][phase]["under_1370ms"],
                )
                for arm in ARMS
            ],
        )

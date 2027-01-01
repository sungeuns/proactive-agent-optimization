"""Reproduce legacy and native resource-change subscriptions on isolated stdio."""

import argparse
import io
import json
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from . import catch_finish_mcp as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-wake-mcp-plan.ko.md"
FILE = ROOT / "results/measured/catch-wake-mcp.json"
WORKER = Path(__file__).resolve().with_suffix(".cjs")
MODULE = "tools/offerwatch_catch_wake_mcp.py"
PLAN_SHA = "f68337e7393f8f08e25fb30de5966595e022b0e555ca33a3ea2cfab552275f28"
PIN = "ccfcadb0406d8df18c609fe08122842bbd4797a06295996ad3cd4677493572ad"
VERSIONS = ("2025-11-25", "2026-07-28")


def seller():
    # Freeze only public price readers and the subscription module.
    core = prior.seller(prior.ring_app())
    buf = io.BytesIO()
    with ZipFile(io.BytesIO(core)) as archive, ZipFile(buf, "w") as target:
        for name in archive.namelist():
            if name != "__main__.py":
                target.writestr(ZipInfo(name), archive.read(name))
        target.writestr(ZipInfo(MODULE), (ROOT / MODULE).read_bytes())
        target.writestr(
            ZipInfo("__main__.py"),
            b"from tools.offerwatch_catch_wake_mcp import run\nrun()\n",
        )
    return buf.getvalue()


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "worker": digest(WORKER.read_bytes()),
        "seller": digest(seller()),
    }


def check(doc):
    rows = []
    for v, c in zip(VERSIONS, doc["clients"], strict=True):
        times = c["first_us"]
        need(
            type(times) is list
            and len(times) == 4
            and all(type(t) is int and 0 < t <= 3_000_000 for t in times)
        )
        rows.append(
            {
                "version": v,
                "subscriptions": 3,
                "cancellations": 3,
                "notices": 6,
                "pairs": 6,
                "refused": 6,
                "quiet": 7,
                "first_us": times,
            }
        )
    exact(
        doc,
        {"sdk": "2.6.0", "interfaces": ["lo"], "sources": sources(), "clients": rows},
    )
    return doc


def sandbox(folder):
    # Reuse the verified MCP sandbox without mounting any private reader.
    command = prior.sandbox(folder)
    i = command.index(prior.WORKER)
    need(
        command[i - 1] == "--ro-bind"
        and command[i + 1] == "/lab/worker.cjs"
        and WORKER.resolve(strict=True) == WORKER
    )
    command[i] = WORKER
    i = command.index(folder / "reader.pyz")
    need(command[i - 1] == "--ro-bind" and command[i + 1] == "/lab/reader.pyz")
    del command[i - 1 : i + 2]
    return command


def measure():
    sig = sources()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        data = seller()
        need(digest(data) == sig["seller"])
        (folder / "seller.pyz").write_bytes(data)
        (folder / "reader.pyz").touch()
        raw = subprocess.check_output(
            sandbox(folder), stdin=subprocess.DEVNULL, env={}, timeout=45
        )
    return check(json.loads(raw) | {"sources": sig})


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(digest(raw) == PIN and raw == canonical(doc))
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as file:
            file.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            doc = measure()
    print(json.dumps(doc["clients"], sort_keys=True))

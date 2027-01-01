"""Offline Trail kit and optional end-to-end SDK probe on local examples."""

import argparse
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_overlap as experiment

ROOT = experiment.source.ROOT
STEM = experiment.STEM
NAME = "OfferWatch-Trail.zip"
KIT = ROOT / "artifacts" / NAME
GUIDE = ROOT / "pilot" / (STEM + ".ko.md")
ENGINE = ROOT / "tools" / STEM.replace("-", "_")
PUBLISHER = ENGINE.with_suffix(".cjs")
SCRIPT = Path(__file__).with_suffix(".cjs")
PLAN = experiment.PLAN.with_name(STEM + "-agent-plan.ko.md")
FILE = experiment.FILE.with_name(STEM + "-agent.json")
PLAN_SHA = "0fe2fccf710157a6c81a0a4db3b355f4c6c3d9d6c154cf5623e74942df2a9149"
PIN = "006e9c3a43bbf316e87513ab70db7695cc6c9818b003ad9987c744da42e5f1fd"
REVISION = "2.6.0"
EXPECTED = {
    "protocol": "2025-11-25",
    "sessions": 5,
    "read": 15,
    "refused": 10,
    "local": 36,
    "checks": 3,
    "empty": 11,
    "replay": 6,
    "withdrawn": 2,
    "observed": [1700000200, 1700000400, 1700000400],
}


def readfile(path):
    require(path.resolve() == path)
    return path.read_bytes()


def public():
    return {
        k + ".json": v.encode("ascii")
        for k, v in json.loads(
            subprocess.check_output(
                [
                    "node",
                    "-e",
                    "console.log(JSON.stringify(require(process.argv[1]).sample()))",
                    str(PUBLISHER),
                ],
                cwd=ROOT,
                timeout=10,
            ),
            object_pairs_hook=unique,
        ).items()
    }


def build():
    merchant = readfile(ENGINE.with_name(ENGINE.name + "_mcp.py"))
    files = {
        "START.ko.md": readfile(GUIDE),
        "try.py": readfile(ENGINE.with_name(ENGINE.name + "_demo.py")),
        "agent/watch.py": readfile(ENGINE.with_name(ENGINE.name + "_watch.py")),
        "agent/merchant.py": merchant,
        "seller/merchant.py": merchant,
    }
    for name, cap in [
        ("early", 100000),
        ("later", 100000),
        ("higher", 102000),
        ("closed", 100000),
    ]:
        config = {"series": "Trial", "sku": "BOOK", "cap": cap, "stop": 1700080000}
        files["agent/" + name + ".json"] = json.dumps(
            config, separators=(",", ":")
        ).encode()
    for name, packet in public().items():
        files["seller/" + name] = packet
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in sorted(files.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100600 << 16
            z.writestr(entry, body)
    return buf.getvalue()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def meta():
    require(sha(readfile(PLAN)) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "publisher": sha(readfile(PUBLISHER)),
        "probe": sha(readfile(SCRIPT)),
        "kit": sha(build()),
        "sdk": REVISION,
    }


def measure():
    sdk = ROOT / "artifacts/mcp/node_modules/@modelcontextprotocol/client/package.json"
    require(json.loads(sdk.read_bytes())["version"] == REVISION)
    raw = build()
    with TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(raw)) as z:
        z.extractall(tmp)
        result = subprocess.check_output(
            ["node", str(SCRIPT), tmp], cwd=ROOT, timeout=60
        )
    stats = json.loads(result, object_pairs_hook=unique)
    require(stats == EXPECTED)
    return meta() | {"checks": stats}


def read():
    raw = readfile(FILE)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(sha(raw) == PIN and doc == meta() | {"checks": EXPECTED})
    return doc


def demo(raw):
    with TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(raw)) as z:
        z.extractall(tmp)
        result = subprocess.check_output(
            [sys.executable, "-I", "-B", "-S", "try.py"], cwd=tmp, timeout=45
        )
    report = json.loads(result, object_pairs_hook=unique)
    require(
        len(report["reviews"]) == 3
        and report["replays"] == 3
        and report["sent"] is False
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    for name in ("measure", "replay", "build"):
        flags.add_argument("--" + name, action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as fp:
            fp.write(experiment.ref.canonical(data))
        print(sha(FILE.read_bytes()))
    else:
        data = read()
        if args.replay:
            require(data == measure())
        raw = build()
        if args.build:
            KIT.parent.mkdir(exist_ok=True)
            require(KIT.resolve() == KIT)
            KIT.write_bytes(raw)
        if KIT.exists():
            require(readfile(KIT) == raw)
        print(NAME, len(raw), demo(raw))
    print(data["checks"])

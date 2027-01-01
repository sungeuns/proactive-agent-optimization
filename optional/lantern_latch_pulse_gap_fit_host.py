"""Exercise the aggregate-only local decision using an isolated OpenClaw exec tool."""

import argparse
import hashlib
import io
import json
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_flash_host as host
from . import lantern_latch_pulse_gap_kit as kit
from .lantern_latch_pulse_relay_host import canonical

WORKER = Path(__file__).resolve().with_suffix(".cjs")
PLAN = kit.ROOT / "research/lantern-latch-pulse-gap-fit-host-plan.ko.md"
FILE = kit.ROOT / "results/measured/lantern-latch-pulse-gap-fit-host.json"
PLAN_SHA = "e9eea9f9d9fdf02d83a9bd2c558b823164c896af55330506beaa7d91b9e63817"
PIN = "32feb4e04f6813cfaebb12c65390c7614d52fc9dcf90af9a73f9c3e65352e249"


def runtime(raw):
    with ZipFile(io.BytesIO(raw)) as z:
        paths = sorted(n for n in z.namelist() if n.endswith(".py"))
        require(len(paths) == len(set(paths)) and "__main__.py" in paths)
        body = b"".join(p.encode() + b"\0" + z.read(p) + b"\0" for p in paths)
    return hashlib.sha256(body).hexdigest()


def sources():
    return {
        "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "worker": hashlib.sha256(WORKER.read_bytes()).hexdigest(),
        "runtime": runtime(kit.build()),
    }


def sandbox(bundle):
    command = host._sandbox()
    for old, new, target in (
        (host.WORKER, WORKER, "/lab/worker.cjs"),
        (host.CLI, bundle, "/tmp/workspace/" + kit.NAME),
    ):
        index = command.index(old)
        require(
            command[index - 1] == "--ro-bind"
            and new.resolve(strict=True) == new
            and new.is_file()
        )
        command[index : index + 2] = [new, target]
    return command


def check(doc):
    expected = [
        ("long", "pilot", "pilot"),
        ("retry", "pilot", "pilot"),
        ("change", "pilot", "timing"),
        ("short", "timing", "timing"),
        ("below", "empty", "empty"),
        ("missing", None, None),
        ("restore", "pilot", "pilot"),
    ]
    rows = [
        {"stage": stage, "code": 0, "reason": reason, "observed": observed}
        if reason
        else {"stage": stage, "code": 2}
        for stage, reason, observed in expected
    ]
    require(doc["sources"]["plan"] == PLAN_SHA)
    require(
        canonical(doc)
        == canonical(
            {
                "rows": rows,
                "sources": sources(),
                "host": host.versions(),
                "command_count": 7,
                "source_unchanged": True,
                "sent": False,
                "may_display": False,
            }
        )
    )
    return doc


def measure():
    sig = sources()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory).resolve() / kit.NAME
        raw = kit.build()
        require(runtime(raw) == sig["runtime"])
        path.write_bytes(raw)
        run = subprocess.run(
            sandbox(path),
            env={},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            timeout=90,
            check=True,
        )
    return check(json.loads(run.stdout, object_pairs_hook=unique) | {"sources": sig})


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as f:
            f.write(canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    print(data["command_count"], "isolated checks")

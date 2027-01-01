"""One fixed OpenClaw exec call per stage, in an ephemeral offline namespace."""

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
from . import lantern_latch_pulse_kit as kit

WORKER = Path(__file__).resolve().with_suffix(".cjs")
FIXTURE = WORKER.with_name("lantern_latch_pulse_relay_host_fixture.py")
PLAN = kit.ROOT / "research/lantern-latch-pulse-relay-host-plan.ko.md"
OUT = kit.ROOT / "results/measured/lantern-latch-pulse-relay-host.json"
PLAN_SHA = "196993b77522eb335bb61202e52e049f9aa2f2d2393bd5e30ff39758b0806382"
RUNTIME = "a72a7a6d9cd83e49fe14f4c3bee018ed54888f923330694fc3725e586ae7ac29"
FRESH = "3b96de37de1b3cc1f6595a65baea9ec2e9ffe48cd876e115399d38cf58f60fd4"
PIN = "bf73aaa8515b5565709bceb6490ecbcc723b5d0d7e0501ef9d91e81290fb5ce5"
MODULES = (
    "audit",
    "cli",
    "continuous",
    "csv",
    "files",
    "fresh",
    "gate",
    "hybrid",
    "local",
    "relay",
    "time",
    "wake",
    "wire",
)


def canonical(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


def runtime(bundle):
    """Only Python execution paths are pinned. Example data and guides may change."""
    with ZipFile(io.BytesIO(bundle)) as archive:
        names = sorted(
            [
                "__main__.py",
                "tools/__init__.py",
                "tools/lantern_flash.py",
                "tools/lantern_latch_pulse.py",
                *(f"tools/lantern_latch_pulse_{name}.py" for name in MODULES),
            ]
        )
        require(all(archive.namelist().count(name) == 1 for name in names))
        require(
            hashlib.sha256(
                archive.read("tools/lantern_latch_pulse_fresh.py")
            ).hexdigest()
            == FRESH
        )
        body = b"".join(
            name.encode() + b"\0" + archive.read(name) + b"\0" for name in names
        )
        return hashlib.sha256(body).hexdigest()


def sandbox(bundle):
    # Keep every isolation option and the installed-version checks of the
    # original lab. Replace only its two read-only application mounts.
    command = host._sandbox()
    for path in (bundle, WORKER, FIXTURE):
        require(path.resolve(strict=True) == path and path.is_file())
    worker, cli = command.index(host.WORKER), command.index(host.CLI)
    require(command[worker - 1] == command[cli - 1] == "--ro-bind")
    require(command[worker + 1] == "/lab/worker.cjs")
    require(command[cli + 1] == "/tmp/workspace/tools/lantern_flash.py")
    command[worker] = WORKER
    command[cli : cli + 2] = [
        bundle,
        "/tmp/workspace/OfferWatch-Changes.zip",
        "--ro-bind",
        FIXTURE,
        "/lab/fixture.py",
    ]
    return command


def measure():
    raw = kit.build()
    require(runtime(raw) == RUNTIME)
    with tempfile.TemporaryDirectory() as folder:
        bundle = Path(folder).resolve() / "OfferWatch-Changes.zip"
        bundle.write_bytes(raw)
        run = subprocess.run(
            sandbox(bundle),
            env={},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            timeout=90,
            check=True,
        )
    doc = json.loads(run.stdout, object_pairs_hook=unique)
    return validate(
        doc
        | {"plan_sha256": PLAN_SHA, "runtime_sha256": RUNTIME, "fresh_sha256": FRESH}
    )


def validate(doc):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    require(runtime(kit.build()) == RUNTIME)
    expected = {
        "host": host.versions(),
        "rows": [
            {
                "stage": label,
                "changed": [device == 1, device == 2],
                "pending": pending,
                "closed": closed,
            }
            for label, device, pending, closed in (
                ("start", 0, 0, 0),
                ("other", 0, 0, 0),
                ("exact", 1, 1, 0),
                ("repeat", 0, 1, 0),
                ("withdraw_first", 2, 1, 1),
                ("withdraw_both", 0, 0, 2),
            )
        ],
        "command_count": 6,
        "output_bytes": 0,
        "source_unchanged": True,
        "may_display": False,
        "sent": False,
        "plan_sha256": PLAN_SHA,
        "runtime_sha256": RUNTIME,
        "fresh_sha256": FRESH,
    }
    require(canonical(doc) == canonical(expected))
    return doc


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(canonical(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        require(canonical(measure()) == canonical(saved))
    print(saved["command_count"], "OpenClaw exec calls, no command output")

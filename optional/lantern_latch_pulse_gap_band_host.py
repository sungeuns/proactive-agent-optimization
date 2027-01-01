"""Exercise one public feed and multiple private reviews using an isolated OpenClaw exec tool."""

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
from . import lantern_latch_pulse_gap_band_kit as kit
from .lantern_latch_pulse_gap_fit_host import runtime
from .lantern_latch_pulse_relay_host import canonical

WORKER = Path(__file__).resolve().with_suffix(".cjs")
PLAN = kit.ROOT / "research/lantern-latch-pulse-gap-band-host-plan.ko.md"
FILE = kit.ROOT / "results/measured/lantern-latch-pulse-gap-band-host.json"
PLAN_SHA = "aaaa28fcbbc10d66a21efdbb194dc8cbd07766152edd641cceaee29af62b029e"
PIN = "9780bbb35293bca898d270bb4ccd69ffc1c94b08f79448c6cb18f4dd1d786031"


def sources(raw=None):
    if raw is None:
        raw = kit.build()
    with ZipFile(io.BytesIO(raw)) as z:
        names = sorted(n for n in z.namelist() if n.startswith(("shop/", "device/")))
        require(len(names) == len(set(names)) == 6)
        examples = b"".join(n.encode() + b"\0" + z.read(n) + b"\0" for n in names)
    return {
        "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "worker": hashlib.sha256(WORKER.read_bytes()).hexdigest(),
        "runtime": runtime(raw),
        "examples": hashlib.sha256(examples).hexdigest(),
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
    rows = [{"stage": "publish", "code": 0, "public_rows": 4}]
    for stage, extra in (
        ("regular", 2),
        ("deeper", 1),
        ("outside", None),
        ("retry", 2),
        ("altered_feed", None),
        ("altered_anchor", None),
        ("restore", 2),
    ):
        if extra is not None:
            rows.append(
                {
                    "stage": stage,
                    "code": 0,
                    "status": "review",
                    "extra_checks": extra,
                    "skipped": 0,
                }
            )
        elif stage == "outside":
            rows.append({"stage": stage, "code": 0, "status": "needs_full_feed"})
        else:
            rows.append({"stage": stage, "code": 2, "status": "hold"})
    require(doc["sources"]["plan"] == PLAN_SHA)
    require(
        canonical(doc)
        == canonical(
            {
                "rows": rows,
                "sources": sources(),
                "host": host.versions(),
                "command_count": 8,
                "input_rows": 14,
                "scheduled": False,
                "source_unchanged": True,
                "sent": False,
                "may_display": False,
            }
        )
    )
    return doc


def measure():
    raw = kit.build()
    sig = sources(raw)
    require(sig["plan"] == PLAN_SHA)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory).resolve() / kit.NAME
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

"""Verify the native OpenClaw session MCP resource path in an isolated lab."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from tools.sale_times import unique

from .catch_kit import finish_app
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-finish-host-plan.ko.md"
WORKER = Path(__file__).resolve().with_suffix(".cjs")
FILE = ROOT / "results/measured/catch-finish-host.json"
PLAN_SHA = "d6fd987c4e04785efe82ca8f31b7d14e81b149eb1118da13c633e5b308cef4e0"
APP_SHA = "407f3550ffa48866c7d98d0a48f8f5cf84071ca53757645eea5e5b4d1c0287f9"
PIN = "d5a5345c4fa7597fb2867f8bc74a35be41526cd99acbb044f4b67483f764392f"
EXPECTED = {
    "openclaw": "2026.12.12",
    "node": "24.19.0",
    "python": "3.14.4",
    "sdk": "2.4.0",
    "runtime_entry": "0d2bff2ec0e414d52df18854afed746f90259bf6b53c48292b773d2711cba41a",
    "bundle": APP_SHA,
    "interfaces": ["lo"],
    "temporary_config": True,
    "readonly_inputs": True,
    "live_gateway": False,
    "model_calls": 0,
    "sessions": 1,
    "tools": 0,
    "resources": 2,
    "successes": 6,
    "host_paused_after_three_failures": True,
    "verified_lengths": [1, 2, 168],
    "refusals": [
        ["append", -32001],
        ["filter", -32002],
        ["changed_prefix", -32001],
        ["rewind", -32001],
    ],
}


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA and digest(finish_app()) == APP_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "worker": digest(WORKER.read_bytes()),
        "script": digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
    }


def sandbox(app):
    from .skill_openclaw import installed

    cmd = [
        installed("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dir",
        "/tmp/home",
        "--tmpfs",
        "/tmp/workspace",
    ]
    runtime = installed("openclaw")
    need(runtime.name == "openclaw.mjs" and runtime.parent.name == "openclaw")
    for source, target in (
        (Path("/usr"), "/usr"),
        (installed("node"), "/lab/node"),
        (runtime.parent, "/lab/openclaw"),
        (WORKER, "/lab/worker.cjs"),
        (app, "/lab/finish.pyz"),
    ):
        need(source.resolve(strict=True) == source)
        cmd.extend(["--ro-bind", source, target])
    cmd.extend(["--remount-ro", "/tmp/workspace", "--chdir", "/tmp/workspace"])
    for key, value in {
        "HOME": "/tmp/home",
        "PATH": "/lab:/usr/bin",
        "LANG": "C.UTF-8",
        "OPENCLAW_CONFIG_PATH": "/tmp/config.json",
        "OPENCLAW_STATE_DIR": "/tmp/state",
        "OPENCLAW_NO_AUTO_UPDATE": "1",
        "OPENCLAW_SKIP_CHANNELS": "1",
    }.items():
        cmd.extend(["--setenv", key, value])
    return [*cmd, "--", "/lab/node", "/lab/worker.cjs"]


def check(doc):
    exact(doc, {"sources": sources(), "checks": EXPECTED})
    return doc


def measure():
    sig = sources()
    with tempfile.TemporaryDirectory() as directory:
        app = Path(directory).resolve() / "finish.pyz"
        raw = finish_app()
        need(digest(raw) == APP_SHA)
        app.write_bytes(raw)
        result = subprocess.check_output(
            sandbox(app), env={}, stdin=subprocess.DEVNULL, timeout=45
        )
    return check(
        {"sources": sig, "checks": json.loads(result, object_pairs_hook=unique)}
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as out:
            out.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            exact(doc, measure())
    print(json.dumps(doc["checks"], sort_keys=True))

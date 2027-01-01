"""Offline host recovery evidence. --replay requests an isolated OpenClaw installation."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from tools.sale_times import unique

from . import catch_finish_host as prior
from .catch_kit import wake_app
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-scout-host-plan.ko.md"
FILE = ROOT / "results/measured/catch-scout-host.json"
WORKER = Path(__file__).resolve().with_suffix(".cjs")
PLAN_SHA = "72ebfedd4684a1d96a3682566a7c56b847de61dce9355206f7a2a0de3dd670e0"
APP_SHA = "dd23edf0239e6314288a6295d4e347dac7b51a07de6f86cf490284438cba05fd"
PIN = "229c6f5f0806e1cf9bd6b33e1bef06883e2c844962bf6e1bbb848d3bde3f6247"


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA and digest(wake_app()) == APP_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "worker": digest(WORKER.read_bytes()),
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "sandbox": digest(Path(prior.__file__).read_bytes()),
    }


def check(doc):
    session = {"reads": 3, "subscription_methods": []}
    expected = {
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
        "synthetic_clock": True,
        "tools": 0,
        "resources": 2,
        "sessions": {
            "first": session | {"lengths": [1]},
            "resume": session | {"lengths": [3]},
            "rewrite": session | {"lengths": [3]},
            "trace": {
                "lengths": [1, 3],
                "reads": 6,
                "subscription_methods": [],
                "traced_reads": 6,
                "before_read": 3,
                "traced_subscribe": 0,
                "traced_listen": 0,
            },
        },
        "device": {
            "initial": ["waiting"] * 5,
            "existing": "fetch",
            "unlisted": "fetch",
            "repeat": "claimed",
            "optout": "withdrawn",
            "late": "too_late",
            "new": "waiting",
            "history": "conflict",
            "restored": "conflict",
        },
    }
    exact(doc, {"sources": sources(), "checks": expected})
    return doc


def sandbox(app):
    command = prior.sandbox(app)
    i = command.index(prior.WORKER)
    need(command[i - 1] == "--ro-bind" and command[i + 1] == "/lab/worker.cjs")
    need(WORKER.resolve(strict=True) == WORKER)
    command[i] = WORKER
    i = command.index(app)
    need(command[i - 1] == "--ro-bind" and command[i + 1] == "/lab/finish.pyz")
    command[i + 1] = "/lab/wake.pyz"
    return command


def measure():
    sig = sources()
    with tempfile.TemporaryDirectory() as folder:
        app = Path(folder).resolve() / "wake.pyz"
        raw = wake_app()
        need(digest(raw) == APP_SHA)
        app.write_bytes(raw)
        result = subprocess.check_output(
            sandbox(app), env={}, stdin=subprocess.DEVNULL, timeout=110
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
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as f:
            f.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            exact(doc, measure())
    print(json.dumps(doc["checks"], sort_keys=True))

"""Verify the archived local agent exercise, or use --replay in an isolated host."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from tools.sale_times import unique

from . import catch_finish_host as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-field-host-plan.ko.md"
FILE = ROOT / "results/measured/catch-field-host.json"
WORKER = Path(__file__).resolve().with_suffix(".cjs")
PLAN_SHA = "1341fd4f44151ee6f318a900cf87eb9c04b06e5642168a5bd91dd639f526006f"
APP_SHA = "42f4ab4fa3e91c27dea6ea6777124cee22484358a40660bfe91d579b5028e96c"
PIN = "1a7b442668b0ca44af1999a779ac4490a2f80280c9c1d85cf8d850e45b1ca2b3"


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "worker": digest(WORKER.read_bytes()),
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "sandbox": digest(Path(prior.__file__).read_bytes()),
    }


def sandbox(app):
    command = prior.sandbox(app)
    i = command.index(prior.WORKER)
    need(command[i - 1] == "--ro-bind" and command[i + 1] == "/lab/worker.cjs")
    need(WORKER.resolve(strict=True) == WORKER)
    command[i] = WORKER
    i = command.index(app)
    need(command[i - 1] == "--ro-bind" and command[i + 1] == "/lab/finish.pyz")
    command[i + 1] = "/lab/delta.zip"
    return command


def bundle():
    for path in (
        ROOT / "OfferWatch-Delta.zip",
        ROOT / "artifacts/OfferWatch-Delta.zip",
    ):
        if path.is_file():
            need(path.resolve() == path)
            raw = path.read_bytes()
            need(digest(raw) == APP_SHA)
            return raw
    from .catch_delta_page import package

    raw = package()
    need(digest(raw) == APP_SHA)
    return raw


def measure():
    sig = sources()
    with tempfile.TemporaryDirectory() as folder:
        app = Path(folder).resolve() / "delta.zip"
        app.write_bytes(bundle())
        result = subprocess.check_output(
            sandbox(app), env={}, stdin=subprocess.DEVNULL, timeout=160
        )
    need(sig == sources())
    return {"sources": sig, "checks": json.loads(result, object_pairs_hook=unique)}


def operation(
    tick,
    size,
    *,
    kind="delta",
    changed=0,
    removed=(),
    cards=(),
    pending=False,
    over=False,
):
    replies = {f"S{i:04}": "local_card" for i in cards}
    if pending:
        replies["S0007"] = "pending"
    if over:
        replies["S0008"] = "over"
    return {
        "tick": tick,
        "kind": kind,
        "bytes": size,
        "changed": changed,
        "removed": [f"S{i:04}" for i in removed],
        "replies": replies,
        "stale": "spent" if 7 in removed else None,
    }


def session(n, *events, traced=False, idle=False, **sizes):
    body = {"reads": n, "subscription_methods": [], "operations": list(events), **sizes}
    if traced:
        body.update(traced_reads=n, subscribe=0, listen=0)
    if idle:
        body["idle_reads"] = [0, 0]
    return body


def expected():
    first = operation(6, 605, changed=3, removed=[7], cards=[9, 10])
    second = operation(7, 374, changed=1)
    final = operation(7, 606, changed=3, removed=[7], cards=[9])
    return {
        "openclaw": "2026.12.12",
        "sdk": "2.4.0",
        "node": "24.19.0",
        "python": "3.14.4",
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
        "templates": 1,
        "sessions": {
            "enroll": session(1, first_bytes=11374),
            "resume": session(
                3,
                operation(2, 492, changed=2, removed=[2], cards=[1]),
                operation(2, 163, kind="same"),
                full_bytes=11262,
            ),
            "evicted": session(
                1, operation(5, 11263, kind="full", cards=[5], pending=True, over=True)
            ),
            "each": session(3, first, second, traced=True, idle=True),
            "wait": session(2, final, traced=True, idle=True),
            "timer": session(
                5,
                first,
                operation(6, 163, kind="same"),
                second,
                operation(7, 163, kind="same"),
                traced=True,
            ),
            "large": session(
                3,
                operation(1, 373, changed=1, cards=[1]),
                first_bytes=112174,
                full_bytes=112174,
            ),
        },
    }


def check(doc):
    exact(doc, {"sources": sources(), "checks": expected()})
    return doc


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc))
    return check(doc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = check(measure())
        with FILE.open("xb") as out:
            out.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            exact(doc, check(measure()))
    sessions = doc["checks"]["sessions"]
    print("Isolated OpenClaw sessions:", len(sessions))
    for key in ("resume", "large"):
        case = sessions[key]
        print(key, "full", case["full_bytes"], "delta", case["operations"][0]["bytes"])


if __name__ == "__main__":
    main()

"""Repeat the native-process replay with the same caller and only its own imports."""

import inspect
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_card as cold
from . import catch_card_run as run
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-card-fast-plan.ko.md"
PLAN_SHA = "90698ccc835389bc0c53e8a41a47595ff053c5a368b311d3c593e012b4e2c71f"
FILE = ROOT / "results/measured/catch-card-fast.json"
FULL = "import sys;sys.path.insert(0,sys.argv[1]);from optional.catch_card_run import caller;caller()"


def bootstrap():
    # No feed content, early termination switches or generated paths in this script.
    return "\n".join(
        (
            "import os, sys, time",
            "from pathlib import Path",
            "sys.path.insert(0,sys.argv[1])",
            "from tools import offerwatch_catch_inbox as inbox",
            "from tools import offerwatch_catch_preview as preview",
            "from tools.offerwatch_catch_inbox import need",
            f"ARMS = {run.ARMS!r}",
            inspect.getsource(run.emit),
            inspect.getsource(run.caller),
            "caller()",
        )
    )


def script():
    full = run.SCRIPT.read_text()
    need(full.count(json.dumps(FULL)) == 1)
    return full.replace(json.dumps(FULL), json.dumps(bootstrap())).encode()


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "original": cold.PIN,
        "fixture": digest(canonical(run.sources())),
        "runner": digest(Path(__file__).read_bytes()),
        "browser": digest(script()),
        "boot": digest(bootstrap().encode()),
    }


def measure():
    baseline = cold.read()
    cold.grade(baseline)
    sig = sources()
    with tempfile.TemporaryDirectory() as tmp:
        bridge = Path(tmp) / "lean.cjs"
        bridge.write_bytes(script())
        with patch.object(run, "SCRIPT", bridge):
            observed = run.measure()
    need(
        sig == sources()
        and observed["sources"] == run.sources() | {"browser": sig["browser"]}
    )
    return observed | {"sources": sig}


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    buf = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(buf)
    print(len(buf), digest(buf))

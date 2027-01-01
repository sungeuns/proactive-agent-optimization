"""Check the measured delay change, adaptive choices and recovery after the slowdown."""

import json
import sys

from . import catch_renew_dispatch as trial
from . import catch_renew_dispatch_pace_run as runner
from .catch_renew_dispatch import ROOT, need, sha

OUT = ROOT / "results/measured/catch-renew-dispatch-pace.json"
PIN = "ad56ed33f51a8e2ff5d8acfc630abdde68e124811d50a90a288808e670a13b8d"


def signatures():
    return {
        **trial.sources(),
        **{
            name: sha((ROOT / name).read_bytes())
            for name in [
                "optional/catch_renew_dispatch_pace_run.py",
                "tools/offerwatch_renew_dispatch_pace.js",
                "research/catch-renew-dispatch-pace-plan.ko.md",
            ]
        },
        "worker": sha(runner.worker_file().encode()),
    }


def verified():
    need(sha(OUT.read_bytes()) == PIN)
    doc = json.loads(OUT.read_bytes())
    need(doc["mode"] == "pace")
    trial.audit(doc)
    return doc


def main():
    print(trial.summary(trial.audit(verified())))
    if sys.argv[1:] == ["--replay"]:
        doc = {"mode": "pace", "sources": signatures(), "data": runner.run()}
        print(trial.summary(trial.audit(doc)))


if __name__ == "__main__":
    main()

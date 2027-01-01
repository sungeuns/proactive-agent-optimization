"""Run the live clock comparison in the existing sealed research environment."""

import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_rival_run as base
from .catch_renew_dispatch import ROOT, compact, need, sha
from .catch_renew_rival_anchor_live import php

RAW = ROOT / "results/measured/catch-renew-rival-anchor-raw.json"


def worker_file():
    src = (ROOT / "optional/catch_renew_rival.cjs").read_text()
    call = "d = api.decide(again, offers, quotes, r.received);"
    need(src.count(call) == 1)
    return src.replace(
        call,
        """const clocks=require("/lab/tools/offerwatch_renew_rival_anchor.js");
      const calibrated=clocks.adjust(policy,offers,quotes,r.received);
      d = api.decide(again, calibrated, quotes, r.received);""",
    )


def sources():
    names = [
        "research/catch-renew-rival-anchor-plan.ko.md",
        "optional/catch_renew_rival_anchor_run.py",
        "optional/catch_renew_rival_anchor_live.py",
        "tools/offerwatch_renew_rival_anchor.js",
    ]
    return (
        base.sources()
        | {p: sha((ROOT / p).read_bytes()) for p in names}
        | {"observe": sha(worker_file().encode()), "http": sha(php().encode())}
    )


def run():
    before = sources()
    need(not RAW.exists())
    call = subprocess.check_output
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "anchored.cjs"
        file.write_text(worker_file())

        def measure(args, *params, **kwargs):
            if "optional.catch_renew_rival_live" not in args:
                return call(args, *params, **kwargs)
            i = args.index("--")
            args[i:i] = ["--ro-bind", file, "/lab/optional/catch_renew_rival.cjs"]
            args[-2:] = ["optional.catch_renew_rival_anchor_live", "anchor"]
            return call(args, *params, **kwargs)

        with (
            patch.object(base, "path", lambda mode: Path(tmp) / "trial.json"),
            patch.object(subprocess, "check_output", measure),
        ):
            base.run("first")
        doc = json.loads((Path(tmp) / "trial.json").read_bytes())
    need(before == sources() and doc["sources"] == base.sources())
    with RAW.open("x") as out:
        out.write(compact({"sources": before, "data": doc["data"]}))
    print("anchor", sha(RAW.read_bytes()), flush=True)


if __name__ == "__main__":
    run()

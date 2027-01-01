"""A recorded local OpenClaw session replay, with no model, profile or network."""

import json
import subprocess
import sys
from hashlib import sha256
from unittest.mock import patch

from . import catch_finish_host as lab
from .catch_renew_choice_records import sessions

ROOT = lab.ROOT
APP = ROOT / "tools/offerwatch_renew_choice.py"
WORKER = ROOT / "optional/catch_renew_choice_host.cjs"
OUT = ROOT / "results/measured/catch-renew-choice-host.json"
PIN = "b72e8b242fc9a0ddded56c7f576c731ac52e87159b7da9c96d5036ea33a6e2de"


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            APP,
            WORKER,
            ROOT / "optional/catch_renew_choice_records.py",
            ROOT / "optional/catch_finish_host.py",
            ROOT / "tools/offerwatch_renew_choice_woo.py",
        )
    }


def verify(doc):
    demo = sessions()[0]
    r = doc["host"]
    lab.exact(
        [r["openclaw"], r["node"], r["entry"]],
        [lab.EXPECTED[k] for k in ("openclaw", "node", "runtime_entry")],
    )
    lab.exact(doc["sources"], sources())
    lab.exact([r["tools"], r["sessions"], r["reads"]], [0, 3, 36])
    steps = []
    for i in range(9):
        for goal in ("save", "return"):
            ok = demo["oracle"][goal][i]
            bad = ["OW-C", "OW-F"] if i == 2 else []
            steps.append(
                {
                    "goal": goal,
                    "index": i,
                    "candidates": sorted(ok + bad),
                    "confirmed": ok,
                    "held": bad,
                }
            )
    lab.exact(r["steps"], steps)
    return r


def measure():
    before = sources()
    with patch.object(lab, "WORKER", WORKER):
        cmd = lab.sandbox(APP)
    raw = subprocess.check_output(
        cmd, env={}, input=json.dumps(sessions()[0]).encode(), timeout=90
    )
    doc = {"sources": before, "host": json.loads(raw)}
    verify(doc)
    return doc


def main():
    if sys.argv[1:] == ["--capture"]:
        if OUT.exists():
            raise FileExistsError(OUT)
        doc = measure()
        with OUT.open("x") as f:
            json.dump(doc, f, indent=2)
    if sha256(OUT.read_bytes()).hexdigest() != PIN:
        raise ValueError("changed evidence")
    doc = json.loads(OUT.read_bytes())
    r = verify(doc)
    if sys.argv[1:] == ["--replay"]:
        lab.exact(measure(), doc)
    print(r["openclaw"], r["reads"], "reads", sha256(OUT.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()

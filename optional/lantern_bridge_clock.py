"""Replay 600 writes with known database creation seconds using the PriceBuddy lab."""

import hashlib
import json
import subprocess
from contextlib import nullcontext
from unittest.mock import patch

from . import lantern_bridge_run as lab
from .lantern_bridge_trial import ROOT, encode, exact, need

PHP = ROOT / "optional/lantern_bridge_clock.php"
FILE = ROOT / "results/measured/lantern-bridge-clock.json"
PIN = "c83b98bea7b5a31cfe2968f9f015b55e7d9140a442ad65b64e281254f90ee7af"


def measure():
    def reader(cmd, env, location):
        if cmd[-1] != lab.PHP:
            return nullcontext(None)
        return nullcontext((cmd[:-1] + [PHP], env, location))

    def read(job, _screen):
        cmd, env, location = job
        proc = subprocess.run(
            cmd, env=env, cwd=location, capture_output=True, timeout=90, check=True
        )
        return json.loads(proc.stdout)

    with patch.object(lab, "service", reader), patch.object(lab, "measure", read):
        doc = lab.run()
    doc.update(writer="bridge-clock", sources=sources())
    return doc


def sources():
    return lab.sources() | {
        p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()
        for p in (
            "optional/lantern_bridge_clock.php",
            "research/lantern-bridge-clock-plan.ko.md",
        )
    }


def check(doc):
    exact(
        sorted(doc), sorted(["writer", "upstream", "lock", "sources", "rows", "http"])
    )
    exact(doc["upstream"], lab.UPSTREAM)
    exact(
        doc["lock"], "545e0b471901f5f6838fd885e798b54ea930967340a2ae56775d269ef8be4a59"
    )
    exact(doc["writer"], "bridge-clock")
    exact(doc["sources"], sources())
    exact(doc["http"], 0)
    same = 0
    for j, (r, d, events) in enumerate(doc["rows"]):
        exact([r, d], [100 * (j // 10), 100 * (1 + j % 10)])
        hit = r + d < 1000
        same += hit
        gold = []
        count = 0
        for delta, amount, alert in (
            (0, 10000, False),
            (d, 9000, True),
            (d + 1500, 9000, hit),
            (d + 3000, 9000, False),
            (d + 5000, 10000, False),
            (d + 7000, 9000, True),
        ):
            count += alert
            gold.append([(r + delta) // 1000, amount, alert, count])
        exact(events, gold)
    need(len(doc["rows"]) == 100)
    return {
        "coincident": same,
        "later": 100 - same,
        "duplicates": same,
        "new_after_restore": 100,
    }


def load():
    raw = FILE.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw)
    need(raw == encode(doc))
    return doc


if __name__ == "__main__":
    print(check(load()))

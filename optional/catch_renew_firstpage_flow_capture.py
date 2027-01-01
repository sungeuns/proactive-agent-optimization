"""Observe public changes in flight on the same clock as the original saves."""

import json
import subprocess
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstpage_capture as base

ROOT = base.ROOT
LAB = base.LAB.with_name("catch_renew_firstpage_flow_lab.cjs")
PLAN = base.PLAN.with_name("catch-renew-firstpage-flow-plan.ko.md")
OUT = base.OUT.with_name("catch-renew-firstpage-flow.json")


def sources():
    return base.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__).resolve(),
            LAB,
            PLAN,
            LAB.with_name("catch_renew_firstpage_flow_live.py"),
        )
    }


def design(n):
    for c in base.design(n):
        yield c | {
            "order": [1, 20, 101] if n == 1 else [101, 20, 1],
            "allowed": c["state"] != "off",
        }


def capture():
    doc = {"sources": sources(), "stores": []}
    for n in (1, 2):
        p = subprocess.run(
            ["node", LAB],
            cwd=ROOT,
            input=json.dumps(list(design(n))),
            text=True,
            stdout=subprocess.PIPE,
            timeout=200,
            check=True,
        )
        doc["stores"].append(json.loads(p.stdout))
    if doc["sources"] != sources():
        raise RuntimeError("capture source drift")
    return doc


if __name__ == "__main__":
    folder = ROOT / "artifacts/ow-firstpage"
    folder.mkdir(exist_ok=True, parents=True)
    raw = (
        json.dumps(capture(), ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    dest = folder / (sha256(raw).hexdigest() + ".json")
    dest.write_bytes(raw)
    print(dest.relative_to(ROOT))

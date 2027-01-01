"""Exercise read-only OpenClaw MCP in a disposable, network-isolated fee trial."""

import argparse
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from . import catch_finish_host as lab

ROOT = lab.ROOT
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-charge-host.json"
APPS = {
    "watch": ROOT / "tools/offerwatch_renew_choice.py",
    "charge": ROOT / "tools/offerwatch_renew_charge.py",
    "settle": ROOT / "tools/offerwatch_renew_charge_settle.py",
    "notice": ROOT / "tools/offerwatch_renew_charge_notice.py",
}
PIN = "a127a7620ac794beb0c5b8d540c287c9ced76f03bc64fa930e7c08913e37dbbe"
SKUS = ["OW-A", "OW-B", "OW-C", "OW-D", "OW-E"]
EXPECTED = {
    **{k: lab.EXPECTED[k] for k in ("openclaw", "node", "python", "interfaces")},
    "entry": lab.EXPECTED["runtime_entry"],
    "sessions": 2,
    "reads": 4,
    "tools": 0,
    "model_calls": 0,
    "sent": 0,
    "current": {"estimate": 99100, "count": 0},
    "superseded": {"estimate": 99000, "count": 5},
    "snapshots": [[], SKUS, SKUS, []],
    "outcomes": {
        "OW-A": "exact",  # Old fee discarded when publication advances.
        "OW-B": "held",  # +1 within budget, no permission.
        "OW-C": "revised",  # Identical +1 with permission.
        "OW-D": "held",  # +1 would violate minimum savings.
        "OW-E": "held",  # Revoked after the second session read.
    },
    "repeats_blocked": 5,
}


def sources():
    paths = [
        WORKER,
        Path(lab.__file__),
        ROOT / "optional/skill_openclaw.py",
        *APPS.values(),
    ]
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    lab.need(raw.count(marker) == 1)
    return {
        "script": lab.digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        **{str(p.relative_to(ROOT)): lab.digest(p.read_bytes()) for p in paths},
    }


def sandbox():
    with patch.object(lab, "WORKER", WORKER):
        cmd = lab.sandbox(APPS["watch"])
    # Keep the same namespace, clean profile and read-only inputs as the finish lab.
    i = cmd.index("--remount-ro")
    for name, path in APPS.items():
        lab.need(path.resolve(strict=True) == path)
        cmd[i:i] = ["--ro-bind", path, f"/lab/{name}.py"]
    return cmd


def verify(doc):
    lab.exact(doc, {"sources": sources(), "host": EXPECTED})
    return doc


def measure():
    before = sources()
    raw = subprocess.check_output(
        sandbox(), env={}, stdin=subprocess.DEVNULL, timeout=60
    )
    return verify(
        {"sources": before, "host": json.loads(raw, object_pairs_hook=lab.unique)}
    )


def read():
    raw = OUT.read_bytes()
    doc = json.loads(raw, object_pairs_hook=lab.unique)
    lab.need(lab.digest(raw) == PIN and lab.canonical(doc) == raw)
    return verify(doc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--capture", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.capture:
        if OUT.exists():
            raise FileExistsError(OUT)
        doc = measure()
        with OUT.open("xb") as f:
            f.write(lab.canonical(doc))
    else:
        doc = read()
        if args.replay:
            lab.exact(doc, measure())
    print(lab.digest(OUT.read_bytes()), doc["host"]["outcomes"])


if __name__ == "__main__":
    main()

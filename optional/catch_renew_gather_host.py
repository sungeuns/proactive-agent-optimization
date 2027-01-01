"""Exercise read-only OpenClaw MCP in a disposable, network-isolated catalog trial."""

import argparse
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from . import catch_finish_host as lab

ROOT = lab.ROOT
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-gather-host.json"
APPS = {
    "watch": ROOT / "tools/offerwatch_renew_choice.py",
    "updates": ROOT / "tools/offerwatch_renew_gather_updates.py",
}
PIN = "5b318d6ebec5f0c133bdc3fe1d5dbd20833af0c40e7a4f612bc2d2ccae79a1c4"
SKUS = ["OW-A", "OW-B", "OW-C", "OW-D", "OW-E", "OW-F"]
FILTERED = ["OW-A", "OW-B", "OW-D", "OW-E"]
RESTORED = [s for s in SKUS if s != "OW-E"]
EXPECTED = {
    **{k: lab.EXPECTED[k] for k in ("openclaw", "node", "python", "interfaces")},
    "entry": lab.EXPECTED["runtime_entry"],
    "sessions": 2,
    "reads": 8,
    "tools": 0,
    "model_calls": 0,
    "sent": 0,
    "hold": {"sku": "OW-C", "price": 99000, "available": False},
    "fee": {"sku": "OW-F", "price": 99001, "available": True},
    "snapshots": [
        [],
        SKUS,
        FILTERED,
        FILTERED,
        FILTERED,
        FILTERED[:-1],
        RESTORED,
        RESTORED,
    ],
    "revisions": [
        {"to": 2, "changed": SKUS},
        {"to": 3, "changed": ["OW-C", "OW-F"]},
        {"to": 4, "changed": ["OW-C", "OW-F"]},
    ],
    "rejected": [
        "wrong_base",
        "old_marker",
        "stale_catalog",
        "old_snapshot",
        "stale_quote_OW-C",
        "stale_quote_OW-F",
    ],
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
    print(lab.digest(OUT.read_bytes()), doc["host"]["snapshots"])


if __name__ == "__main__":
    main()

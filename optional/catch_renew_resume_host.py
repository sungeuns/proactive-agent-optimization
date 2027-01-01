"""Exercise read-only OpenClaw MCP in a disposable, network-isolated catalog trial."""

import argparse
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from . import catch_finish_host as lab

ROOT = lab.ROOT
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-resume-host.json"
APPS = {
    "device": ROOT / "tools/offerwatch_renew_resume_device.py",
    "mcp": ROOT / "tools/offerwatch_renew_resume_mcp.py",
    "resume": ROOT / "tools/offerwatch_renew_resume.py",
    "updates": ROOT / "tools/offerwatch_renew_gather_updates.py",
}
PIN = "45b8e7a84a967cbdb6bf24498b13ce6c4c607b1fa98b73ec4558555296de3911"
EXPECTED = {
    **{k: lab.EXPECTED[k] for k in ("openclaw", "node", "python", "interfaces")},
    "entry": lab.EXPECTED["runtime_entry"],
    "sessions": 2,
    "reads": 11,
    "tools": 0,
    "model_calls": 0,
    "sent": 0,
    "snapshots": [
        ["OW-" + letter for letter in code]
        for code in ("", "", "BCDE", "BCDE", "BCE", "", "", "BCE", "CE", "CE", "")
    ],
    "states": ["hold" if i in (2, 6, 7, 11) else "ready" for i in range(1, 12)],
    "rejected": [
        "mismatched_head",
        "rollback",
        "different_total",
        "old_quote",
        "duplicate",
        "expired",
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
        cmd = lab.sandbox(APPS["device"])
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

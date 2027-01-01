"""Replay a merchant backup and mixed enrollment dates through isolated OpenClaw MCP."""

import argparse
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from . import catch_finish_host as lab
from . import catch_renew_keepsake_cases as cases
from . import catch_renew_resume as recorded
from . import catch_renew_resume_host as base

ROOT = lab.ROOT
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-keepsake-host.json"
APPS = {
    **base.APPS,
    "keepsake": ROOT / "tools/offerwatch_renew_keepsake.py",
}
PIN = "867da7773f9b397dc3b407ca4472937802ddd5fc4c5096ec7663c72316159751"
# Explicit outcomes of the 64 watched products, independently checked by full replay.
CANDIDATES = [
    "OW-" + code
    for code in [
        "09",
        "10",
        "16",
        "21",
        "24",
        "25",
        "30",
        "34",
        "36",
        "40",
        "45",
        "46",
        "49",
        "54",
        "60",
        "61",
        "A",
        "B",
        "E",
        "F",
        "G",
    ]
]
AFTER = [sku for sku in CANDIDATES if sku != "OW-G"]
EXPECTED = {
    **{
        k: base.EXPECTED[k]
        for k in ("openclaw", "node", "python", "interfaces", "entry")
    },
    "sessions": 3,
    "reads": 7,
    "tools": 0,
    "model_calls": 0,
    "sent": 0,
    "snapshots": [[], [], CANDIDATES, AFTER, AFTER, [], []],
    "states": ["ready", "hold", "ready", "ready", "ready", "ready", "ready"],
    "rejected": ["stale_merchant_marker", "duplicate_accept"],
    "revoked": "OW-G",
    "enrollments": [[1, 43, 43], [4, 21, 64]],
    "accepted": AFTER,
    "candidates": [
        {
            "sku": k,
            "revision": 6,
            "total": cases.plan.PRICES[k] + 4000,
            "witness": 5 if k == "OW-F" else 2,
        }
        for k in CANDIDATES
    ],
}


def inputs():
    """Reuse the 64-product shop recording, not the artificially masked journal."""
    records = [
        row["board"]["result"]["rows"] for row in recorded.load("first")["bench"]
    ]
    lab.need(len(records) == 6 and all(len(row) == 64 for row in records))
    groups = {"1": [], "4": []}
    for i, k in enumerate(cases.plan.SKUS):
        join, cap = cases.prefs("mixed", i, k)
        groups[str(join)].append({"sku": k, "cap": cap, "mode": "continuous"})
    return {
        "boards": [
            recorded.feed.u.render(("demo", cases.plan.ZONE, i, rows)).decode()
            for i, rows in enumerate(records, 1)
        ],
        "groups": groups,
    }


def sources():
    paths = [
        WORKER,
        Path(base.__file__),
        Path(lab.__file__),
        Path(cases.__file__),
        Path(cases.plan.__file__),
        Path(recorded.__file__),
        ROOT / "optional/skill_openclaw.py",
        *APPS.values(),
    ]
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    lab.need(raw.count(marker) == 1)
    return {
        "script": lab.digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        "record": recorded.PINS["first"],
        "inputs": lab.digest(lab.canonical(inputs())),
        **{str(p.relative_to(ROOT)): lab.digest(p.read_bytes()) for p in paths},
    }


def sandbox():
    with patch.object(base, "WORKER", WORKER), patch.object(base, "APPS", APPS):
        return base.sandbox()


def verify(doc):
    lab.exact(doc, {"sources": sources(), "host": EXPECTED})
    return doc


def measure():
    before = sources()
    data = lab.canonical(inputs())
    lab.need(before["inputs"] == lab.digest(data))
    raw = subprocess.check_output(sandbox(), env={}, input=data, timeout=60)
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

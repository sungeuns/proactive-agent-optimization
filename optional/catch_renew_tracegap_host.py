"""Replay partial and repaired WooCommerce journals through isolated OpenClaw MCP."""

import argparse
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_tracegap as gaps

from . import catch_finish_host as lab
from . import catch_renew_resume as recorded
from . import catch_renew_resume_host as base
from . import catch_renew_tracegap_cases as cases

ROOT = lab.ROOT
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-tracegap-host.json"
APPS = {
    **base.APPS,
    "project": ROOT / "tools/offerwatch_renew_tracegap_board.py",
    "gaps": Path(gaps.__file__),
}
PIN = "802ff5a8c8b0b71841a1a5286797a8091ec828a6645bfc19a165883b85a44c90"
EXPECTED = {
    **{
        k: base.EXPECTED[k]
        for k in ("openclaw", "node", "python", "interfaces", "entry")
    },
    "sessions": 3,
    "reads": 8,
    "tools": 0,
    "model_calls": 0,
    "sent": 0,
    "snapshots": [[], [], [], [], [], [], ["OW-A", "OW-F"], ["OW-A", "OW-F"]],
    "states": ["ready", "hold", "ready", "hold", "ready", "hold", "ready", "ready"],
    "rejected": ["changed_same_revision"],
    "revoked": [True, True],
    "witnesses": [[], [["OW-A", 2], ["OW-F", 5]]],
}


def inputs():
    """Keep all 64 offers in the public input. Only the local CLI sees the four watches."""
    records = [
        row["board"]["result"]["rows"] for row in recorded.load("first")["bench"]
    ]
    lab.need(len(records) == 6 and all(len(row) == 64 for row in records))
    visible, archive = cases.mask("partial", records)
    source = {
        sku: [archive.get((sku, i), pair) for i, pair in enumerate(history, 1)]
        for sku, history in visible.items()
    }
    repaired, rounds = gaps.recover(visible, source)
    lab.need(len(rounds) == 1 and len(rounds[0]) == 26)
    return {
        "first": recorded.feed.u.render(
            ("demo", cases.plan.ZONE, 1, records[0])
        ).decode(),
        "current": recorded.feed.u.render(
            ("demo", cases.plan.ZONE, 6, records[-1])
        ).decode(),
        "partial": gaps.render(visible).decode(),
        "repaired": gaps.render(repaired).decode(),
    }


def sources():
    paths = [
        WORKER,
        Path(base.__file__),
        Path(lab.__file__),
        Path(cases.__file__),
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

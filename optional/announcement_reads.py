"""Measure the text an isolated installed fetching tool actually returned."""

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from .announcement_panel import STYLES, panel

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/announcement-reads.json"


def extract(rows, *, wide=False):
    binary = shutil.which("openclaw")
    if not binary:
        raise RuntimeError("Install the pinned reader first")
    proc = subprocess.run(
        [
            "node",
            "optional/fetch_announcements.cjs",
            binary,
            *(["--wide"] if wide else []),
        ],
        input=json.dumps(rows, ensure_ascii=False).encode(),
        cwd=ROOT,
        capture_output=True,
        timeout=200,
        check=False,
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode()[-1200:])
    data = json.loads(proc.stdout)
    for page, row in zip(rows, data["samples"], strict=True):
        if isinstance(page, dict):
            if row["media"] != "text/markdown":
                raise ValueError("Negotiation changed")
            page = page["notice.md"]
        if row["sha256"] != hashlib.sha256(page.encode()).hexdigest():
            raise ValueError("Unexpected public source")
    return data


def run():
    fixtures = panel()
    data = extract([r["pages"][s] for r in fixtures for s in STYLES])
    rows = iter(data.pop("samples"))
    data["cases"] = [
        {
            "id": r["id"],
            "kind": r["kind"],
            "expected": r["expected"],
            "results": {s: next(rows)["results"] for s in STYLES},
        }
        for r in fixtures
    ]
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    out = run()
    if parser.parse_args().check:
        if out != json.loads(REPORT.read_bytes()):
            raise SystemExit("Reader drift")
    else:
        REPORT.write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    print(len(out["cases"]), out["openclaw"])

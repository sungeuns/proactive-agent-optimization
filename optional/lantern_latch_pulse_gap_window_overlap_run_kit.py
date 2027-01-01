"""Build the self-contained seller and agent pilot. Verify in isolated processes."""

import argparse
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_overlap_run as client
from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_agent as trail
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

STEM = trail.STEM + "-run"
GUIDE = ROOT / "pilot" / (STEM + ".ko.md")
KIT = ROOT / "artifacts/OfferWatch-Run.zip"
BASE = ROOT / "tools" / STEM.replace("-", "_")
EXT = {"html": "html", "json": "json", "run": "run.json"}
CASES = ("open-direct", "open-hidden", "late-direct", "late-hidden")
USER = {"series": "Trial", "sku": "BOOK", "cap": 100000, "stop": 1700080000}
EXPECTED = {
    "cases": 4,
    "reviews": {
        "html": {"opening": 1, "wait": 2},
        "json": {"opening": 1, "wait": 2},
        "run": {"opening": 2, "wait": 4},
    },
    "duplicates": 0,
    "withdrawn": 6,
    "sent": False,
}


def history(case):
    need(case in CASES)
    prices = [
        None if case.startswith("late-") else 99000,
        120000 if case.endswith("-direct") else 99000,
        101000,
        99000,
    ]
    rows = []
    for i, total in enumerate(prices, 1):
        items = {"PEN": 88000}
        if total is not None:
            items["BOOK"] = total
        rows.append((1700000000 + i * 100, items))
    return rows


def build():
    members = {
        "START.ko.md": trail.readfile(GUIDE),
        "run.py": trail.readfile(BASE.with_suffix(".py")),
        "demo.py": trail.readfile(BASE.with_name(BASE.name + "_demo.py")),
    }
    for mode in EXT:
        for policy in ("opening", "wait"):
            user = USER | {"mode": mode, "wait": policy == "wait"}
            members[f"private/{mode}-{policy}.json"] = canonical(user)
    for case in CASES:
        tables = history(case)
        # The device sleeps at observation 3, so only the last export can include it.
        for i in (1, 2, 4):
            sample = tables[:i]
            members[f"seller/{case}/{i}.json"] = canonical(sample)
            for mode, suffix in EXT.items():
                members[f"public/{case}/{i}.{suffix}"] = client.publish(
                    mode, USER["series"], sample
                )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as out:
        for name, contents in sorted(members.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100600 << 16
            out.writestr(entry, contents)
    return buffer.getvalue()


def verify(raw):
    """Recreate a hidden price rise without sharing the agent's private settings."""
    need(raw == build())
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(raw)) as z:
        need(z.testzip() is None)
        z.extractall(tmp)
        root = Path(tmp).resolve()

        def invoke(*args, body=b""):
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-S", *args],
                cwd=root,
                input=body,
                capture_output=True,
                check=True,
                timeout=15,
            )
            need(not result.stderr)
            return result.stdout

        exact(json.loads(invoke("demo.py"), object_pairs_hook=unique), EXPECTED)
        for mode, suffix in EXT.items():
            db = f"private/{mode}.db"
            for i in (1, 2, 4):
                source = z.read(f"seller/late-hidden/{i}.json")
                packet = invoke("run.py", "publish", mode, "Trial", body=source)
                need(packet == z.read(f"public/late-hidden/{i}.{suffix}"))
                step = (
                    ("init", db, f"private/{mode}-wait.json")
                    if i == 1
                    else ("sync", db)
                )
                clock = str(1700000000 + i * 100)
                args = ("run.py", *step, clock, clock)
                outcome = json.loads(
                    invoke(*args, body=packet), object_pairs_hook=unique
                )
                flags = {"may_display": False, "scheduled": False, "sent": False}
                if i == 4 and mode == "run":
                    expected = {
                        "status": "review",
                        "observed": 1700000400,
                        "over_at": 1700000300,
                        "total": 99000,
                    }
                else:
                    expected = {"status": {1: "waiting", 2: "started", 4: "empty"}[i]}
                exact(outcome, expected | flags)
                if i == 4:
                    repeat = json.loads(
                        invoke(*args, body=packet), object_pairs_hook=unique
                    )
                    exact(repeat, {"status": "replay"} | flags)
                    closed = json.loads(
                        invoke("run.py", "withdraw", db), object_pairs_hook=unique
                    )
                    exact(closed, {"status": "withdrawn"} | flags)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    raw = build()
    verify(raw)
    need(KIT.resolve() == KIT)
    if args.build:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
    if KIT.exists():
        need(KIT.read_bytes() == raw)
    print(KIT.name, len(raw), digest(raw))

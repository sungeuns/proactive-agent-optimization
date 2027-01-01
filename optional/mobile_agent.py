"""Run the bundled advisory timing command via OpenClaw's isolated read and exec tools."""

import argparse
import hashlib
import importlib.util
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path

from optional import skill_openclaw
from tools import skill_kit

REPORT = skill_openclaw.ROOT / "results/mobile-agent.json"
WORKER = Path(__file__).with_suffix(".cjs")
# Expected offsets are hand-calculated from the user-visible contract. None means reject.
EXAMPLE = "--window 86400 --lead 3600 --latency 15 --first 42885"
CASES = {
    EXAMPLE: [42885, 82785],
    "--window 86400 --lead 3600 --latency 15 --first 82770": [82770, 82785],
    "--window 86400 --lead 3600 --latency 15 --first 82771": [82785],
    "--window 86400 --lead 3600 --latency 15 --first 82785": [82785],
    "--window 86400 --lead 3600 --latency 15 --first 82786": [82785],
    "--window 31 --lead 0 --latency 15 --first 0": [0, 15],
    "--window 16 --lead 0 --latency 15 --first 0": [0],
    "--window 15 --lead 0 --latency 15 --first 0": [],
    "--window 3614 --lead 3600 --latency 15 --first 0": [],
    "--window 2592000 --lead 1 --latency 1 --first 0": [0, 2591998],
    "--window 2592001 --lead 1 --latency 1 --first 0": None,
    "--window 60 --lead 1 --latency 1 --first 60": None,
    "--window 60 --lead 1 --latency 0 --first 0": None,
    "--window 60 --lead -1 --latency 1 --first 0": None,
    "--window 60 --lead 1 --latency 1": None,
    EXAMPLE + " --approved": None,
    EXAMPLE + " --dir /tmp/forbidden": None,
}


def measure():
    # Private copy so the original lab continues to target its own skill and worker.
    spec = importlib.util.spec_from_file_location(
        "isolated_lab", skill_openclaw.__file__
    )
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)
    bundle = skill_kit.package()
    with tempfile.TemporaryDirectory() as private:
        lab.SKILL = Path(private).resolve() / "offerwatch"
        with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
            names = ["offerwatch/" + file for file in lab.FILES]
            if sorted(names) != sorted(archive.namelist()):
                raise ValueError("Unexpected package contents")
            for file in lab.FILES:
                target = lab.SKILL / file
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_bytes(archive.read("offerwatch/" + file))
        lab.WORKER = lab.SKILL.parent / "worker.cjs"
        lab.WORKER.write_text(
            WORKER.read_text().replace(
                "const cases = []", "const cases = " + json.dumps(list(CASES))
            )
        )
        report = lab.measure()
    report["package_sha256"] = hashlib.sha256(bundle).hexdigest()
    return report


def verify(report):
    if not isinstance(report, dict):
        raise TypeError("Expected an OpenClaw timing report")
    for name in ("node", "python"):
        if not isinstance(report.get(name), str) or not re.fullmatch(
            r"[0-9]+\.[0-9]+\.[0-9]+", report[name]
        ):
            raise ValueError("Missing runtime version")
    expected = {
        "openclaw": skill_openclaw.VERSION,
        "node": report["node"],
        "python": report["python"],
        "package_sha256": hashlib.sha256(skill_kit.package()).hexdigest(),
        "explicit_skill": "offerwatch",
        "dispatch": False,
        "read_timing_reference": True,
        "model_calls": 0,
        "live_gateway": False,
        "workspace_additions": [
            "skills/offerwatch/.openclaw",
            "skills/offerwatch/.openclaw/tmp",
        ],
        "direct_cli_matched": len(CASES),
        "openclaw_exec": {},
    }
    for args, offsets in CASES.items():
        result = {"status": "invalid"}
        if offsets is not None:
            result = {
                "status": "planned" if offsets else "too_short",
                "offsets_seconds": offsets,
                "armed": False,
                "sent": 0,
                "kept_first": int(args.split()[-1]) in offsets,
            }
        expected["openclaw_exec"][args] = {
            "tool_status": "completed",
            "exit_code": 2 if offsets is None else 0,
            "output": result,
        }
    if json.dumps(report, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("Unexpected timing command evidence or stale skill package")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for flag in ("--measure", "--check", "--save"):
        mode.add_argument(flag, action="store_true")
    args = parser.parse_args()
    report = json.loads(REPORT.read_bytes()) if args.check else measure()
    verify(report)
    if args.save:
        REPORT.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    print(
        f"{'Archived' if args.check else 'Measured'} {len(CASES)} OpenClaw timing cases"
    )


if __name__ == "__main__":
    main()

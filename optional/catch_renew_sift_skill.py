"""Verify the Sift workspace skill and its recorded isolated OpenClaw test."""

import argparse
import io
import json
import re
import subprocess
import zipfile
from hashlib import sha256
from pathlib import Path

from . import catch_renew_sift_kit as kit
from .skill_openclaw import VERSION, installed

ROOT = Path(__file__).resolve().parents[1]
NAME = "offerwatch-sift"
SKILL = ROOT / "pilot" / NAME / "SKILL.md"
OUT = ROOT / "docs/downloads/offerwatch-sift-skill.zip"
REPORT = ROOT / "results/measured/catch-renew-sift-skill.json"
WORKER = Path(__file__).with_suffix(".cjs")
COMMAND = "python3 -I -B -S OfferWatch-Sift.zip demo both"
PIN = "6f15416cdbde2b882b4aa8ba4e050dab2a6ae8b13cdd87612e58b76bf35ef404"


def need(ok):
    if not ok:
        raise ValueError("Sift skill evidence mismatch")


def bundle():
    for path in (SKILL, kit.OUT):
        need(path.resolve(strict=True) == path and path.is_file())
    instructions = SKILL.read_bytes()
    need(instructions.startswith(b"---\nname: offerwatch-sift\ndescription: "))
    need(COMMAND.encode() in instructions)
    program = kit.bundle()
    need(kit.OUT.read_bytes() == program)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for file, blob in ((kit.OUT.name, program), ("SKILL.md", instructions)):
            info = zipfile.ZipInfo(NAME + "/" + file)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, blob, compress_type=zipfile.ZIP_STORED)
    return data.getvalue()


def verify(record):
    result = kit.demo.replay(kit.samples(), "both")
    digest = sha256(json.dumps(result, separators=(",", ":")).encode()).hexdigest()
    for key in ("node", "python"):
        need(re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", record[key]))
    expected = {
        "openclaw": VERSION,
        "node": record["node"],
        "python": record["python"],
        "interfaces": ["lo"],
        "archive_sha256": sha256(bundle()).hexdigest(),
        "worker_sha256": sha256(WORKER.read_bytes()).hexdigest(),
        "discovery": {
            "name": NAME,
            "source": "openclaw-workspace",
            "eligible": 1,
            "prompt": 1,
            "invocation": "/skill offerwatch-sift demo",
            "selected": NAME,
            "read": True,
            "dispatch": False,
        },
        "execution": {
            "command": COMMAND,
            "exit_code": 0,
            "cli_sha256": digest,
            "tool_sha256": digest,
            "observed": result["cases"]["both"]["strategies"]["json"],
        },
        "controls": {
            "disabled_hidden": True,
            "disabled_selection_blocked": True,
            "missing_zip_still_listed": True,
            "missing_zip_exit": 2,
        },
        "model_calls": 0,
        "live_gateway": False,
    }
    need(json.dumps(record, sort_keys=True) == json.dumps(expected, sort_keys=True))


def measure():
    package = installed("openclaw").parent
    metadata = json.loads((package / "package.json").read_bytes())
    need(metadata.get("name") == "openclaw" and metadata.get("version") == VERSION)
    need(OUT.resolve(strict=True) == OUT and OUT.read_bytes() == bundle())
    need(WORKER.resolve(strict=True) == WORKER and WORKER.is_file())
    args = [
        installed("bwrap"),
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/tmp/home",
        "--dir",
        "/tmp/workspace",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
    ]
    for source, target in (
        ("/usr", "/usr"),
        (installed("node"), "/lab/node"),
        (package, "/lab/openclaw"),
        (WORKER, "/lab/worker.cjs"),
        (OUT, "/lab/skill.zip"),
    ):
        args.extend(["--ro-bind", source, target])
    for key, value in {
        "HOME": "/tmp/home",
        "PATH": "/lab:/usr/bin",
        "LANG": "C.UTF-8",
        "OPENCLAW_STATE_DIR": "/tmp/state",
        "OPENCLAW_CONFIG_PATH": "/tmp/config.json",
    }.items():
        args.extend(["--setenv", key, value])
    args.extend(["--chdir", "/tmp/workspace", "--", "/lab/node", "/lab/worker.cjs"])
    run = subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        env={},
        check=True,
        timeout=150,
    )
    return json.loads(run.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument(
        "--write", action="store_true", help="Build the workspace skill ZIP"
    )
    options.add_argument(
        "--measure",
        action="store_true",
        help="Run OpenClaw in a new network and filesystem namespace",
    )
    args = parser.parse_args()
    blob = bundle()
    need(OUT.resolve() == OUT)
    if args.write:
        OUT.write_bytes(blob)
        return
    need(OUT.read_bytes() == blob)
    if args.measure:
        record = measure()
        verify(record)
        print(json.dumps(record, indent=2))
        return
    raw = REPORT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    verify(json.loads(raw))
    print(OUT.name, len(blob), sha256(blob).hexdigest())


if __name__ == "__main__":
    main()

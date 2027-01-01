"""Compare direct and OpenClaw exec replay of isolated synthetic campaigns."""

import argparse
import json
import re
import subprocess
from pathlib import Path

from .skill_openclaw import ROOT, VERSION, installed

WORKER = Path(__file__).with_suffix(".cjs")
OUT = ROOT / "results/resend-openclaw.json"
FILES = tuple(
    "tools/" + name + ".py"
    for name in (
        "basket_choice",
        "digest",
        "offer_line",
        "perks",
        "resend",
        "sale_times",
        "shipping_update",
        "variants",
    )
) + tuple(
    "examples/resend/" + name for name in ("first.html", "next.html", "local.json")
)


def sandbox():
    package = installed("openclaw").parent
    metadata = json.loads((package / "package.json").read_bytes())
    if metadata.get("name") != "openclaw" or metadata.get("version") != VERSION:
        raise SystemExit("Expected tested OpenClaw release")
    command = [
        installed("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dir",
        "/tmp/home",
        "--tmpfs",
        "/tmp/workspace",
    ]
    mounts = [
        (Path("/usr"), "/usr"),
        (installed("node"), "/lab/node"),
        (package, "/lab/openclaw"),
        (WORKER, "/lab/worker.cjs"),
        *((ROOT / name, "/tmp/workspace/" + name) for name in FILES),
    ]
    for source, target in mounts:
        if source.resolve(strict=True) != source or (
            target.startswith("/tmp/") and not source.is_file()
        ):
            raise SystemExit("Expected plain lab files")
        command.extend(["--ro-bind", source, target])
    command.extend(
        ["--remount-ro", "/tmp/workspace", "--chdir", "/tmp/workspace", "--clearenv"]
    )
    for name, value in {
        "HOME": "/tmp/home",
        "PATH": "/lab:/usr/bin",
        "LANG": "C.UTF-8",
        "OPENCLAW_STATE_DIR": "/tmp/state",
        "OPENCLAW_CONFIG_PATH": "/tmp/config.json",
    }.items():
        command.extend(["--setenv", name, value])
    return [*command, "--", "/lab/node", "/lab/worker.cjs"]


def measure():
    result = subprocess.run(
        sandbox(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        timeout=100,
        env={},
        check=False,
    )
    if result.returncode:
        raise SystemExit("Private OpenClaw execution did not complete")
    return json.loads(result.stdout)


def verify(data):
    for field in ("node", "python"):
        if type(data.get(field)) is not str or not re.fullmatch(
            r"\d+\.\d+\.\d+", data[field]
        ):
            raise ValueError("Missing interpreter version")

    def candidate(revision, code, discount):
        return {
            "status": "check_cart",
            "revision": revision,
            "candidates": [
                {
                    "code": code,
                    "discount": discount,
                    "shipping": 0,
                    "estimate": 110000 - discount,
                }
            ],
        }

    initial = candidate(1, "perk01", 20000)
    corrected = candidate(2, "perk02", 15000)
    cases = {
        "quiet": {"status": "quiet", "candidates": []},
        "initial": initial,
        "correction": corrected,
        "late": corrected,
        "repeat": corrected,
        "forgotten": initial,
        "revoked": {"status": "revoked", "candidates": []},
        "offer_end": {"status": "expired", "revision": 2, "candidates": []},
        "approval_end": {"status": "expired", "candidates": []},
        "overwrite": "rejected",
        "conflict": "rejected",
        "reopen": corrected,
    }
    files = ("one.html", "two.html", "three.html")
    rows = {
        name: {
            "exit": 2 if result == "rejected" else 0,
            "result": result,
            "files": sorted(files[:i]),
        }
        for i, (name, result) in enumerate(cases.items())
    }
    expected = {
        "openclaw": VERSION,
        "python": data["python"],
        "node": data["node"],
        "interfaces": ["lo"],
        "readonly": True,
        "temporary_config": True,
        "manual": rows,
        "openclaw_exec": rows,
        "statuses": dict.fromkeys(rows, "completed"),
        "model_calls": 0,
        "live_gateway": False,
    }
    if json.dumps(data, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("Unexpected isolated OpenClaw observation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    for key in ("check", "save", "measure"):
        modes.add_argument("--" + key, action="store_true")
    args = parser.parse_args()
    if args.save and OUT.exists():
        parser.error("Use --check for saved data or --measure for a new run")
    raw = json.loads(OUT.read_bytes()) if args.check else measure()
    verify(raw)
    if args.save:
        with OUT.open("x") as f:
            f.write(json.dumps(raw, indent=2, sort_keys=True) + "\n")
    print(raw["openclaw"], len(raw["openclaw_exec"]))

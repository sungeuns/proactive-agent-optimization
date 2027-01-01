"""Inspect a local OfferWatch workspace skill in an ephemeral OpenClaw sandbox."""

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "pilot/offerwatch"
REPORT = ROOT / "results/skill-openclaw.json"
WORKER = Path(__file__).with_suffix(".cjs")
VERSION = "2026.12.12"
FILES = ("SKILL.md", "scripts/watch.py", "references/inputs.md", "agents/openai.yaml")
COMMAND = "python3 -I -B scripts/watch.py demo"
DEMO = {
    "status": "ok",
    "sequence": ["above_limit", "candidate", "repeat", "stopped"],
    "total_krw": 90000,
    "sent": 0,
}


def installed(name):
    path = shutil.which(name)
    if not path:
        raise SystemExit(f"Expected a local installation of {name}")
    return Path(path).resolve(strict=True)


def measure():
    package = installed("openclaw").parent
    metadata = json.loads((package / "package.json").read_bytes())
    if metadata.get("name") != "openclaw" or metadata.get("version") != VERSION:
        raise SystemExit("Expected the tested OpenClaw release")
    binds = [
        ("/usr", "/usr"),
        (installed("node"), "/lab/node"),
        (package, "/lab/openclaw"),
        (WORKER, "/lab/worker.cjs"),
    ]
    for name in FILES:
        source = SKILL / name
        if source.resolve(strict=True) != source or not source.is_file():
            raise SystemExit("Expected ordinary packaged skill files")
        binds.append((source, "/tmp/workspace/skills/offerwatch/" + name))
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
        "--dir",
        "/tmp/workspace",
    ]
    for source, target in binds:
        command.extend(["--ro-bind", source, target])
    command.extend(["--chdir", "/tmp/workspace", "--clearenv"])
    for key, value in {
        "HOME": "/tmp/home",
        "PATH": "/lab:/usr/bin",
        "LANG": "C.UTF-8",
        "OPENCLAW_STATE_DIR": "/tmp/state",
        "OPENCLAW_CONFIG_PATH": "/tmp/config.json",
    }.items():
        command.extend(["--setenv", key, value])
    process = subprocess.run(
        [*command, "--", "/lab/node", "/lab/worker.cjs"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        check=False,
        timeout=120,
        env={},
    )
    if process.returncode:
        raise SystemExit("Isolated skill test failed")
    return json.loads(process.stdout)


def verify(report):
    if not isinstance(report, dict):
        raise TypeError("Missing report")
    for key in ("node", "python"):
        if not isinstance(report.get(key), str) or not re.fullmatch(
            r"[0-9]+\.[0-9]+\.[0-9]+", report[key]
        ):
            raise ValueError("Missing version")
    skill = (SKILL / "SKILL.md").read_text()
    frontmatter = re.match(r"---\n(.*?)\n---\n", skill, re.DOTALL)
    if not frontmatter:
        raise ValueError("Expected skill frontmatter")
    meta = frontmatter[1]
    description = re.search(r"^description: (.+)$", meta, re.MULTILINE)
    if (
        "name: offerwatch" not in meta.splitlines()
        or not description
        or COMMAND not in skill
        or "references/inputs.md" not in skill
        or any(not (SKILL / path).is_file() for path in FILES)
    ):
        raise ValueError("Skill packaging or instructions changed")
    expected = {
        "openclaw": VERSION,
        "node": report["node"],
        "python": report["python"],
        "discovery": {
            "name": "offerwatch",
            "description": description[1].strip('"'),
            "source": "openclaw-workspace",
            "eligible": True,
            "listed": 1,
            "model_visible": True,
            "user_invocable": True,
            "command_visible": True,
            "prompt_name_description_location": True,
        },
        "expansion": {
            "message": "/skill offerwatch demo",
            "selected": "offerwatch",
            "read_instructions": True,
            "dispatch": False,
            "demo_in_instructions": True,
            "reference_read": True,
        },
        "execution": {
            "command": COMMAND,
            "manual": DEMO,
            "openclaw_exec": DEMO,
            "exit_code": 0,
        },
        "controls": {
            "missing_script_listed_in_prompt": True,
            "missing_script_exit_code": 2,
            "disabled_in_prompt": False,
            "disabled_selection_blocked": True,
        },
        "model_calls": 0,
        "live_gateway": False,
    }
    if json.dumps(report, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("Unexpected OpenClaw evidence")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    result = json.loads(REPORT.read_bytes()) if args.check else measure()
    verify(result)
    if args.save:
        REPORT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(
        "Archived checks passed"
        if args.check
        else "OfferWatch discovered and expanded, both demos match, two controls checked"
    )


if __name__ == "__main__":
    main()

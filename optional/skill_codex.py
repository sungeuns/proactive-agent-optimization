"""Measure repository skill discovery via an offline, isolated Codex app-server."""

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "pilot/offerwatch"
REPORT = ROOT / "results/skill-codex.json"
NAME = "offerwatch"
FILES = ("SKILL.md", "agents/openai.yaml", "references/inputs.md", "scripts/watch.py")
DEMO = {
    "status": "ok",
    "sequence": ["above_limit", "candidate", "repeat", "stopped"],
    "total_krw": 90000,
    "sent": 0,
}
CWD = {"root": "/lab/project", "nested": "/lab/project/shop", "other": "/lab/other"}
RELATIVE = ".agents/skills/offerwatch"
PHASES = ("absent", "ordinary", "invalid", "installed", "nested_only", "removed")


def exchange(process, method, number=None, **params):
    """Only metadata queries. Never start threads, turns or commands through Codex."""
    if method not in ("initialize", "initialized", "skills/list"):
        raise ValueError("Unexpected method")
    request = {"method": method, "params": params}
    if number is not None:
        request["id"] = number
    process.stdin.write(json.dumps(request) + "\n")
    process.stdin.flush()
    if number is None:
        return None
    for line in process.stdout:
        message = json.loads(line)
        if "error" in message or message.get("method") == "error":
            raise ValueError("Codex request failed")
        if "id" not in message:
            continue
        if message["id"] != number or "result" not in message:
            raise ValueError("Unexpected Codex response")
        return message["result"]
    raise ValueError("Codex exited without a response")


def summarize(result, expected_path, description):
    """Keep only the target's catalog state, no paths, host metadata or raw errors."""
    rows = result["data"]
    by_cwd = {r["cwd"]: r for r in rows}
    if len(rows) != len(CWD) or set(by_cwd) != set(CWD.values()):
        raise ValueError("Unexpected working directories")
    summary = {}
    for key, cwd in CWD.items():
        entry = by_cwd[cwd]
        selected = [s for s in entry["skills"] if s["name"] == NAME]
        if len(selected) > 1:
            raise ValueError("Ambiguous skill")
        if selected:
            skill = selected[0]
            if (
                skill["path"] != str(expected_path)
                or skill["scope"] != "repo"
                or skill["enabled"] is not True
                or skill["description"] != description
            ):
                raise ValueError("Unexpected skill metadata")
        summary[key] = {"enabled_repo": bool(selected), "errors": len(entry["errors"])}
    return summary


def inspect(process):
    home = Path("/home/guest/.codex")
    # The bundled metadata uses one plain (unquoted) line for its bilingual description.
    text = Path("/fixture/SKILL.md").read_text(encoding="utf-8")
    description = re.search(r"(?m)^description: (.+)$", text)[1].strip()
    info = exchange(
        process,
        "initialize",
        0,
        clientInfo={"name": "offerwatch_lab", "version": "0.1.0"},
    )
    if info["codexHome"] != str(home):
        raise ValueError("Unexpected CLI home")
    exchange(process, "initialized")
    ordinary = Path(CWD["root"]) / "pilot/offerwatch"
    installed = Path(CWD["root"]) / RELATIVE
    nested = Path(CWD["nested"]) / RELATIVE
    observations = {}
    for number, phase in enumerate(PHASES, 1):
        if phase == "ordinary":
            shutil.copytree("/fixture", ordinary)
        elif phase == "invalid":
            installed.mkdir(parents=True)
            (installed / "SKILL.md").write_text(
                "---\nname: offerwatch\n---\nMissing description.\n"
            )
        elif phase == "installed":
            installed.rename("/lab/invalid")
            ordinary.rename(installed)
        elif phase == "nested_only":
            nested.parent.mkdir(parents=True)
            installed.rename(nested)
        elif phase == "removed":
            nested.rename(ordinary)
        payload = exchange(
            process, "skills/list", number, cwds=list(CWD.values()), forceReload=True
        )
        location = nested if phase == "nested_only" else installed
        observations[phase] = summarize(payload, location / "SKILL.md", description)
    return observations


def worker():
    """Entry point in the disposable mount, network, IPC and PID namespaces."""
    if Path.cwd() != Path("/lab") or not Path("/fixture/SKILL.md").is_file():
        raise ValueError("Missing isolated workspace")
    Path("/home/guest/.codex").mkdir(parents=True)
    for folder in ("root", "other"):
        subprocess.run(["git", "init", "-q", CWD[folder]], check=True)
    Path(CWD["nested"]).mkdir()
    version = subprocess.check_output(["codex", "--version"], text=True).strip()
    with subprocess.Popen(
        ["codex", "app-server"],
        cwd=CWD["root"],
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as process:
        try:
            cases = inspect(process)
        finally:
            process.terminate()
    # Deliberately run this as a separate local process after Codex exits.
    raw = subprocess.check_output(
        ["/usr/bin/python3", "-I", "-B", "scripts/watch.py", "demo"],
        cwd=Path(CWD["root"]) / "pilot/offerwatch",
        timeout=10,
    )
    return {
        "cli": version,
        "skill": NAME,
        "phases": cases,
        "manual_demo": json.loads(raw),
    }


def command(bwrap, cli):
    # The only project inputs visible in the guest are this worker and the fixture.
    return [
        bwrap,
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--tmpfs",
        "/home",
        "--tmpfs",
        "/lab",
        "--ro-bind",
        str(Path(cli).resolve()),
        "/opt/codex",
        "--ro-bind",
        str(Path(__file__).resolve()),
        "/opt/lab.py",
        *[
            part
            for path in FILES
            for part in ("--ro-bind", str(SOURCE / path), "/fixture/" + path)
        ],
        "--clearenv",
        "--setenv",
        "PATH",
        "/opt:/usr/bin",
        "--setenv",
        "HOME",
        "/home/guest",
        "--setenv",
        "CODEX_HOME",
        "/home/guest/.codex",
        "--setenv",
        "GIT_CONFIG_NOSYSTEM",
        "1",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--chdir",
        "/lab",
        "--",
        "/usr/bin/python3",
        "-I",
        "-B",
        "-c",
        "import json, runpy; print(json.dumps(runpy.run_path('/opt/lab.py')['worker']()))",
    ]


def measure():
    bwrap = shutil.which("bwrap")
    cli = shutil.which("codex")
    if not bwrap or not cli:
        raise ValueError("Need Bubblewrap and a standalone Codex binary")
    if (
        SOURCE.is_symlink()
        or any(not (SOURCE / path).is_file() for path in FILES)
        or any(
            (SOURCE / path).is_symlink() or (SOURCE / path).parent.is_symlink()
            for path in FILES
        )
    ):
        raise ValueError("Expected a standalone, local OfferWatch skill package")
    result = subprocess.run(
        command(bwrap, cli), env={}, capture_output=True, timeout=60, check=False
    )
    if result.returncode:
        raise ValueError(
            "Isolated Codex measurement failed. Check Bubblewrap support and CLI version."
        )
    data = json.loads(result.stdout)
    data["nested_sandbox_warning"] = (
        b"needs access to create user namespaces" in result.stderr
    )
    return data


def verify(data):
    if (
        set(data) != {"cli", "skill", "phases", "manual_demo", "nested_sandbox_warning"}
        or type(data["nested_sandbox_warning"]) is not bool
        or data["manual_demo"] != DEMO
        or type(data["manual_demo"]["sent"]) is not int
        or type(data["manual_demo"]["total_krw"]) is not int
        or not re.fullmatch(r"codex-cli \d+\.\d+\.\d+", data["cli"])
        or data["skill"] != NAME
        or set(data["phases"]) != set(PHASES)
    ):
        raise ValueError("Unexpected discovery report")
    for phase, cases in data["phases"].items():
        if set(cases) != set(CWD):
            raise ValueError("Unexpected coverage")
        for key, outcome in cases.items():
            enabled = (phase == "installed" and key in ("root", "nested")) or (
                phase == "nested_only" and key == "nested"
            )
            errors = int(phase == "invalid" and key != "other")
            if (
                set(outcome) != {"enabled_repo", "errors"}
                or outcome["enabled_repo"] is not enabled
                or type(outcome["errors"]) is not int
                or outcome["errors"] != errors
            ):
                raise ValueError("Unexpected discovery behavior")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--check", action="store_true", help="Validate saved observations only"
    )
    action.add_argument("--replay", action="store_true", help="Rediscover and compare")
    action.add_argument("--save", action="store_true", help="Rediscover and save")
    args = parser.parse_args()
    data = json.loads(REPORT.read_bytes()) if args.check else measure()
    verify(data)
    encoded = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
    if args.save:
        REPORT.write_bytes(encoded)
    elif encoded != REPORT.read_bytes():
        raise SystemExit("Stored discovery report differs")
    print(data["cli"], len(PHASES) * len(CWD), "skill catalog observations")


if __name__ == "__main__":
    main()

"""Read and test the local OfferWatch skill through isolated Hermes tools."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

COMMIT = "3158e0779add50282a6fa69e16e4eb2a26a9a623"
ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "pilot/offerwatch"
RESULT = ROOT / "results/skill-hermes.json"
NAME = "offerwatch"
SCRIPT = "scripts/watch.py"
COMMAND = "python3 -I -B scripts/watch.py demo"
REFERENCE = "references/inputs.md"
FILES = ("SKILL.md", SCRIPT, "agents/openai.yaml", REFERENCE)
CONTROL = (
    "Check or stop an approved local OfferWatch price watch, or try a synthetic discount alert demo. "
    "Use for OfferWatch 가격 알림, 배송비 포함 실결제액 확인, or checking new cart terms against a local ow-lab/1 seller snapshot."
)
EXPECTED = {
    "status": "ok",
    "sequence": ["above_limit", "candidate", "repeat", "stopped"],
    "total_krw": 90000,
    "sent": 0,
}


def require(ok, problem):
    if not ok:
        raise ValueError(problem)


def child():
    sys.path[:0] = ["/lab/code", "/lab/site"]
    from agent.prompt_builder import build_skills_system_prompt
    from agent.skill_utils import get_skill_desc_limit
    from tools.skills_tool import skill_view, skills_list
    from tools.terminal_tool import terminal_tool

    home = Path("/tmp/profile")
    require(os.environ["HERMES_HOME"] == str(home), "Wrong disposable profile")
    folder = home / "skills" / NAME

    def absent():
        listing = json.loads(skills_list())
        missing = json.loads(skill_view(NAME))
        require(
            listing.get("success")
            and not listing["skills"]
            and missing.get("success") is False,
            "Expected an empty skill catalog",
        )
        return {"count": len(listing["skills"]), "found": missing["success"]}

    before = absent()
    shutil.copytree("/lab/skill", folder)
    after = json.loads(skills_list())
    require(
        after.get("success") and len(after["skills"]) == 1, "Expected one local skill"
    )
    (listing,) = after["skills"]

    def prompt_row(root):
        prompt = build_skills_system_prompt(skills_dir_override=root)
        prefix = "- " + NAME + ": "
        (row,) = [
            line.strip()
            for line in prompt.splitlines()
            if line.strip().startswith(prefix)
        ]
        return row.removeprefix(prefix)

    alternate = Path("/tmp/alternate/skills/offerwatch")
    shutil.copytree(folder, alternate)
    skill_file = alternate / "SKILL.md"
    skill_file.write_text(
        skill_file.read_text().replace(listing["description"], CONTROL, 1)
    )
    index = {
        "description_limit": get_skill_desc_limit(),
        "control": prompt_row(alternate.parent),
        "package": prompt_row(folder.parent),
    }
    view = json.loads(skill_view(listing["name"]))
    require(
        view.get("success") and view["skill_dir"] == str(folder),
        "Unexpected skill view",
    )
    matches = {}
    for path in (SCRIPT, REFERENCE):
        linked = json.loads(skill_view(view["name"], file_path=path))
        require(
            linked.get("success") and linked["file"] == path, "Unavailable linked file"
        )
        matches[path] = linked["content"] == (folder / path).read_text()
    require(COMMAND in view["content"], "The demo command is missing")
    # The probe explicitly requests this fixed tool call. No model chooses a skill.
    output = json.loads(
        terminal_tool(command=COMMAND, workdir=view["skill_dir"], timeout=15)
    )
    require(
        output.get("exit_code") == 0 and not output.get("error"),
        "Demo failed in Hermes terminal_tool",
    )
    demo = json.loads(output["output"])
    require(demo == EXPECTED, "Unexpected synthetic result")
    folder.rename("/tmp/unlisted")
    removed = absent()
    capture = {
        "hermes_commit": COMMIT,
        "before": before,
        "after_removal": removed,
        "listing": listing,
        "prompt_index": index,
        "view": {
            "name": view["name"],
            "path": view["path"],
            "description": view["description"],
            "matches_file": view["content"] == Path("/lab/skill/SKILL.md").read_text(),
            "contains_command": COMMAND in view["content"],
            "linked": view["linked_files"],
            "linked_matches": matches,
            "ready": view.get("readiness_status"),
        },
        "terminal": {
            "tool": "terminal_tool",
            "selection": "explicit",
            "command": COMMAND,
            "exit_code": output["exit_code"],
            "output": demo,
        },
    }
    print(json.dumps(capture, ensure_ascii=False))


def capture(files):
    """Import only the pinned Hermes checkout and a Python environment."""
    base = Path.home() / ".hermes"
    sites = [
        p
        for p in base.glob(
            "installs/*/environments/*/venv/lib/python3.14/site-packages"
        )
        if (p / "ruamel").is_dir()
    ]
    require(sites, "Missing installed Hermes runtime")
    site = max(sites, key=lambda p: p.stat().st_mtime)
    python = (site.parents[2] / "bin/python").resolve().parents[1]
    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
    }
    with TemporaryDirectory() as temp:
        root = Path(temp)
        src = root / "src"
        skill = root / "skill"
        src.mkdir()
        require(files.keys() == set(FILES), "Unexpected skill input")
        for filename, content in files.items():
            destination = skill / filename
            destination.parent.mkdir(exist_ok=True, parents=True)
            destination.write_bytes(content)
        with (
            subprocess.Popen(
                ["git", "archive", COMMIT, "*.py", "hermes_cli/process_supervisor.sh"],
                cwd=base / "hermes-agent",
                env=env,
                stdout=subprocess.PIPE,
            ) as proc,
            tarfile.open(fileobj=proc.stdout, mode="r|") as archive,
        ):
            for member in archive:
                if (
                    member.isfile()
                    and member.name.endswith((".py", ".sh"))
                    and not member.name.startswith(
                        ("tests/", "evals/", "skills/", "scripts/")
                    )
                ):
                    archive.extract(member, src, filter="data")
        require(proc.returncode == 0, "Missing pinned Hermes checkout")
        cmd = [
            "bwrap",
            "--die-with-parent",
            "--new-session",
            "--unshare-net",
            "--unshare-pid",
            "--unshare-ipc",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib64",
            "/lib64",
            "--symlink",
            "usr/bin",
            "/bin",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
        ]
        for path, name in (
            (python, "python"),
            (site, "site"),
            (src, "code"),
            (skill, "skill"),
            (Path(__file__).resolve(), "run.py"),
        ):
            cmd.extend(["--ro-bind", str(path), "/lab/" + name])
        cmd += ["--chdir", "/tmp", "--clearenv"]
        for key, value in {
            "HOME": "/tmp",
            "HERMES_HOME": "/tmp/profile",
            "PATH": "/lab/python/bin:/usr/bin",
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "ANONYMIZED_TELEMETRY": "false",
            "TERMINAL_ENV": "local",
        }.items():
            cmd.extend(["--setenv", key, value])
        cmd += ["--", "/lab/python/bin/python3", "-IB", "/lab/run.py"]
        return json.loads(
            subprocess.check_output(cmd, env=env, stdin=subprocess.DEVNULL, timeout=75)
        )


def skill_files():
    files = {}
    for filename in FILES:
        path = SKILL / filename
        require(
            path.resolve() == path and path.is_file(),
            "Expected the self-contained pilot files",
        )
        files[filename] = path.read_bytes()
    return files


def verify(report, files):
    """Check local record consistency only. No Hermes installation required."""
    text = files["SKILL.md"].decode()
    require(text.startswith("---\n") and "\n---\n" in text, "Expected front matter")
    header, body = text[4:].split("\n---\n", 1)
    require(COMMAND in body, "Missing demo")
    fields = dict(line.split(": ", 1) for line in header.splitlines() if ": " in line)
    require(fields.get("name") == NAME, "Unexpected skill name")
    description = fields["description"].strip().strip("\"'")
    require(description, "Missing description")

    def preview(text):
        if len(text) <= 60:
            return text
        return text[:58].rsplit(" ", 1)[0].rstrip(" .,;:-/") + "..."

    empty = {"count": 0, "found": False}
    expected = {
        "hermes_commit": COMMIT,
        "before": empty,
        "after_removal": empty,
        "listing": {"name": NAME, "category": None, "description": description},
        "prompt_index": {
            "description_limit": 60,
            "control": preview(CONTROL),
            "package": preview(description),
        },
        "view": {
            "name": NAME,
            "path": NAME + "/SKILL.md",
            "description": description,
            "matches_file": True,
            "contains_command": True,
            "ready": "available",
            "linked": {"scripts": [SCRIPT], "references": [REFERENCE]},
            "linked_matches": {SCRIPT: True, REFERENCE: True},
        },
        "terminal": {
            "tool": "terminal_tool",
            "selection": "explicit",
            "command": COMMAND,
            "exit_code": 0,
            "output": EXPECTED,
        },
    }
    require(
        json.dumps(report, sort_keys=True) == json.dumps(expected, sort_keys=True),
        "Unexpected Hermes skill record",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    files = skill_files()
    report = json.loads(RESULT.read_bytes()) if args.check else capture(files)
    verify(report, files)
    if args.save:
        RESULT.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf8",
        )
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    child() if __file__ == "/lab/run.py" else main()

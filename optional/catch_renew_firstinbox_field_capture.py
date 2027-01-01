"""Run a disposable, network-isolated Hermes session recovery trial."""

import json
import os
import signal
import subprocess
import sys
import tarfile
import tempfile
from hashlib import sha256
from pathlib import Path

COMMIT = "3158e0779add50282a6fa69e16e4eb2a26a9a623"
SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[1]
PLAN = ROOT / "research/catch-renew-firstinbox-field-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-firstinbox-field.json"
WORK = ROOT / "artifacts/ow-firstinbox-field"
CLI = "ow-trial-thread"
RAW = "ow-trial-price"
CRON = "ow-trial-cron"
MSG = "ow-trial-message"
IDLE = "관심 상품 확인 대기"
MARK = "관심 상품 다시 확인 · A17"
PRICE = "예전 합계 110000원"
USER = "이 대화에서 관심 상품을 확인할게요."


def need(ok):
    if not ok:
        raise ValueError("Unexpected FirstInbox trial state")


LINK = SCRIPT.with_name("catch_renew_firstinbox_field_link.py")
APPS = [
    ROOT / f"tools/offerwatch_renew_{s}.py"
    for s in ("firstinbox", "firstgrid_split", "firstgrid_read", "firstgrid")
]


def sources():
    return {
        str(path.relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
        for path in [SCRIPT, PLAN, LINK, *APPS]
    }


def capture():
    # Archive tracked files only. No profile, configuration, sockets or host
    # writable paths are mounted. The checkout is fixed for offline replay.
    versions = sources()
    base = Path.home() / ".hermes"
    sites = [
        p
        for p in base.glob(
            "installs/*/environments/*/venv/lib/python3.14/site-packages"
        )
        if (p / "ruamel").is_dir()
    ]
    need(sites)
    site = max(sites, key=lambda p: p.stat().st_mtime)
    python = (site.parents[2] / "bin/python").resolve().parents[1]
    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
    }
    WORK.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        src = Path(temp)
        with (
            subprocess.Popen(
                [
                    "git",
                    "archive",
                    COMMIT,
                    "*.py",
                    "hermes_cli/data",
                    "hermes_cli/process_supervisor.sh",
                ],
                cwd=base / "hermes-agent",
                env=env,
                stdout=subprocess.PIPE,
            ) as proc,
            tarfile.open(fileobj=proc.stdout, mode="r|") as arc,
        ):
            for f in arc:
                if f.isfile() and not f.name.startswith(
                    ("tests/", "evals/", "skills/", "scripts/")
                ):
                    arc.extract(f, src, filter="data")
        need(proc.returncode == 0)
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
            (SCRIPT, "run.py"),
            (LINK, "link.py"),
            *((p, p.name) for p in APPS),
        ):
            cmd.extend(["--ro-bind", str(path), "/lab/" + name])
        cmd.extend(["--chdir", "/tmp", "--clearenv"])
        for key, value in {
            "HOME": "/tmp",
            "HERMES_HOME": "/tmp/profile",
            "PATH": "/lab/python/bin:/usr/bin",
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "ANONYMIZED_TELEMETRY": "false",
        }.items():
            cmd.extend(["--setenv", key, value])
        cmd.extend(["--", "/lab/python/bin/python3", "-IB", "/lab/run.py"])
        raw = subprocess.check_output(
            cmd, env=env, stdin=subprocess.DEVNULL, timeout=200
        )
    return {"sources": versions, "hermes_commit": COMMIT, "trial": json.loads(raw)}


def worker(op):
    from link import linked
    from persistence.conversation.messages import NewMessage
    from persistence.conversation.sessions import NewSession
    from persistence_assembly import open_persistence, profile_scope

    if op in ("resume", "ack"):
        print(json.dumps(linked(op)))
        return
    scope = profile_scope()
    need(scope.profile_dir == Path("/tmp/profile"))
    with open_persistence(scope, eager=True) as db:

        def start(sid, source):
            db.sessions.create(NewSession(sid, source))
            if source == "cli":
                db.messages.append(sid, NewMessage("user", USER))

        if op == "init":
            start(CLI, "cli")
            start(RAW, "cli")
            start(MSG, "cli")
            start(CRON, "cron")
            need(db.sessions.set_title(CLI, IDLE))
            need(db.sessions.set_title(RAW, "금액 기록"))
            need(db.sessions.set_title(MSG, "본문 기록"))
        elif op == "noise":
            for n in range(24):
                start(f"ow-other-{n:02}", "cli")
        elif op in ("before", "after", "retry"):
            linked(op)
            if op == "before":
                os.kill(os.getpid(), signal.SIGKILL)
            db.messages.append(CRON, NewMessage("assistant", MARK))
            db.messages.append(RAW, NewMessage("assistant", PRICE, message_uid="a17"))
            db.messages.append(
                MSG, NewMessage("assistant", MARK, message_uid="event-a17")
            )
            obj = db.sessions.get(CLI)
            need(obj.pinned and obj.title in (IDLE, MARK) and obj.source == "cli")
            need(db.sessions.set_title(CLI, MARK))
            if op == "after":
                os.kill(os.getpid(), signal.SIGKILL)
        else:
            raise ValueError(op)


def run(*args, killed=False):
    proc = subprocess.run(
        [sys.executable, "-IB", str(SCRIPT), *args],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
        timeout=45,
    )
    need(proc.returncode == (-signal.SIGKILL if killed else 0))
    return proc.stdout.strip()


def sessions(*args):
    return run("sessions", *args)


def snapshot():
    # Preserve command text. JSONL is restricted to the session identity,
    # title and stored conversation so unrelated runtime metadata is omitted.
    outputs = {
        name: sessions(*args)
        for name, args in [
            ("default", ["list"]),
            ("all", ["list", "--all", "--limit", "64"]),
            ("pinned", ["pinned"]),
            ("index", ["pinned", "--json"]),
        ]
    }
    return outputs


def transcript():
    result = []
    for line in sessions("export", "-").splitlines():
        row = json.loads(line)
        result.append(
            {
                "id": row["id"],
                "source": row["source"],
                "title": row.get("title"),
                "messages": [
                    [m["role"], m["content"], m.get("message_uid")]
                    for m in row["messages"]
                ],
            }
        )
    return result


def trial():
    Path("/tmp/profile").mkdir()
    run("init")
    out = {"pin": sessions("pin", CLI, RAW, MSG)}
    run("before", killed=True)
    out["before"] = transcript()
    run("after", killed=True)
    out["after"] = transcript()
    out["restart_index"] = sessions("pinned", "--json")
    out["retries"] = 11
    for _ in range(out["retries"]):
        run("retry")
    out["export"] = transcript()
    out["small"] = snapshot()
    run("noise")
    out["busy"] = snapshot()
    out["fresh"] = json.loads(run("resume"))
    need(out["fresh"] == {"decision": "display", "total": 109000})
    out["confirmed"] = json.loads(run("ack"))
    out["unpin"] = sessions("unpin", CLI)
    out["removed"] = sessions("pinned", "--json")
    out["reset"] = sessions("rename", CLI, IDLE)
    out["rename"] = sessions("rename", MSG, MARK)
    out["misbound"] = sessions("pinned", "--json")
    return out


if __name__ == "__main__":
    if SCRIPT == Path("/lab/run.py"):
        need(Path.cwd() == Path("/tmp") and os.environ["HERMES_HOME"] == "/tmp/profile")
        sys.path[:0] = ["/lab", "/lab/code", "/lab/site"]
        if len(sys.argv) == 1:
            print(json.dumps(trial(), ensure_ascii=False))
        elif sys.argv[1] == "sessions":
            from hermes_cli.main import main

            sys.argv[0] = "hermes"
            sys.exit(main())
        else:
            worker(sys.argv[1])
    else:
        raw = (json.dumps(capture(), ensure_ascii=False, indent=2) + "\n").encode()
        path = WORK / (sha256(raw).hexdigest() + ".json")
        with path.open("xb") as out:
            out.write(raw)
        print(path.name)

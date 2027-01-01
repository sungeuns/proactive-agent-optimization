"""Run an OpenClaw service in a disposable network namespace with synthetic data only."""

import argparse
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "results/nativehost.json"
KIT = "OfferWatch-Native.zip"
PLUGIN = ("index.mjs", "package.json", "openclaw.plugin.json")
ID = "offerwatch-fixture"
PATH = "/plugins/offerwatch/fixture"
TRACE = Path("/tmp/trial/trace")


def require(ok, reason="Unexpected isolated host result"):
    if not ok:
        raise ValueError(reason)


def sandbox(smoke=False):
    from .skill_openclaw import VERSION, installed

    package = installed("openclaw").parent
    meta = json.loads((package / "package.json").read_bytes())
    require((meta["name"], meta["version"]) == ("openclaw", VERSION))
    mounts = [
        (Path("/usr"), "/usr"),
        (installed("node"), "/lab/node"),
        (package, "/lab/node_modules/openclaw"),
        (Path(__file__), "/lab/test.py"),
        *((ROOT / "optional/nativehost" / key, "/lab/plugin/" + key) for key in PLUGIN),
    ]
    if not smoke:
        archive = ROOT / "artifacts" / KIT
        if not archive.is_file():
            archive = ROOT / KIT
        mounts.append((archive, "/lab/" + KIT))
    params = [
        installed("bwrap"),
        "--new-session",
        "--die-with-parent",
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
    for src, dest in mounts:
        require(src.resolve(strict=True) == src)
        params.extend(["--ro-bind", src, dest])
    params.extend(["--chdir", "/tmp/workspace", "--clearenv"])
    for key, value in {
        "HOME": "/tmp/home",
        "OPENCLAW_HOME": "/tmp/home",
        "PATH": "/lab:/usr/bin",
        "OPENCLAW_CONFIG_PATH": "/tmp/config.json",
        "OPENCLAW_STATE_DIR": "/tmp/state",
        "OPENCLAW_SKIP_CHANNELS": "1",
        "OPENCLAW_NO_AUTO_UPDATE": "1",
        "OPENCLAW_DISABLE_BONJOUR": "1",
        "NO_COLOR": "1",
        "DO_NOT_TRACK": "1",
        "LANG": "C.UTF-8",
    }.items():
        params.extend(["--setenv", key, value])
    return [
        *params,
        "--",
        "/usr/bin/python3",
        "-I",
        "-B",
        "/lab/test.py",
        "smoke" if smoke else "full",
    ]


def measure(smoke=False):
    raw = subprocess.check_output(
        sandbox(smoke), env={}, stdin=subprocess.DEVNULL, timeout=150
    )
    return json.loads(raw)


@contextmanager
def gateway():
    require(__file__ == "/lab/test.py" and os.environ["HOME"] == "/tmp/home")
    token = secrets.token_hex(32)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    config = {
        "gateway": {
            "mode": "local",
            "port": port,
            "bind": "loopback",
            "auth": {"mode": "token", "token": token},
            "controlUi": {"enabled": False},
        },
        "agents": {
            "defaults": {
                "workspace": "/tmp/workspace",
                "skipBootstrap": True,
                "heartbeat": {"every": "0m"},
            }
        },
        "browser": {"enabled": False},
        "update": {"checkOnStart": False},
        "plugins": {
            "load": {"paths": ["/lab/plugin"]},
            "allow": [ID],
            "entries": {ID: {"enabled": True}},
        },
        "logging": {"file": "/tmp/gateway.log"},
    }
    Path("/tmp/config.json").write_text(json.dumps(config))

    def request(body, *, auth=True):
        conn = HTTPConnection("127.0.0.1", port, timeout=9)
        headers = {"Authorization": "Bearer " + token} if auth else {}
        try:
            conn.request("POST", PATH, body, headers)
            reply = conn.getresponse()
            data = reply.read(8192)
            return reply.status, json.loads(data) if reply.status == 200 else None
        finally:
            conn.close()

    with Path("/tmp/gateway-output").open("wb") as output:
        proc = subprocess.Popen(
            ["/lab/node", "/lab/node_modules/openclaw/openclaw.mjs", "gateway", "run"],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=output,
        )
    try:
        until = time.monotonic() + 50
        while proc.poll() is None and time.monotonic() < until:
            try:
                if request("x:ping")[0] == 400 and TRACE.exists():
                    break
            except (OSError, HTTPException):
                pass
            time.sleep(0.2)
        else:
            raise RuntimeError("Isolated plugin route did not become ready")
        yield request
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=18)
        require(proc.returncode == 0, "Disposable Gateway did not shut down normally")


def trial(smoke):
    os.umask(0o077)
    require(os.environ["HOME"] == "/tmp/home")
    require(os.environ["OPENCLAW_STATE_DIR"] == "/tmp/state")
    require(Path.cwd() == Path("/tmp/workspace"))
    require(socket.if_nameindex() == [(1, "lo")])
    TRACE.parent.mkdir(mode=0o700)
    summary = {
        "interfaces": ["lo"],
        "node": subprocess.check_output(["/lab/node", "--version"]).decode().strip(),
        "python": sys.version.split()[0],
        "openclaw": json.loads(
            Path("/lab/node_modules/openclaw/package.json").read_bytes()
        )["version"],
        "calls": [],
        "plugin": {
            k: hashlib.sha256((Path("/lab/plugin") / k).read_bytes()).hexdigest()
            for k in PLUGIN
        },
    }
    if not smoke:
        summary["kit"] = hashlib.sha256((Path("/lab") / KIT).read_bytes()).hexdigest()

    def call(body):
        status, result = request(body)
        require(status == 200, f"Unexpected response {body} {status}")
        summary["calls"].append([body, result])
        return result

    def wait_for(watch):
        until = time.monotonic() + 12
        while time.monotonic() < until:
            if any(entry[:3] == [watch, "tick", "checked"] for entry in trace()):
                return
            time.sleep(0.08)
        raise RuntimeError(f"Missed scheduled check {trace()}")

    def trace():
        return [json.loads(line) for line in TRACE.read_text().splitlines()]

    with gateway() as request:
        summary["unauthenticated"] = request("a:begin", auth=False)[0]
        summary["invalid"] = request("x:begin")[0]
        call("a:take")
        if not smoke:
            for key in (
                "a:begin",
                "a:notice",
                "a:notice",
                "b:begin",
                "b:notice",
                "b:stop",
                "d:begin",
                "d:notice",
                "e:begin",
                "e:notice",
                "f:begin",
                "f:notice",
                "g:begin",
                "g:notice",
            ):
                call(key)
            for watch in "adefg":
                wait_for(watch)
            for key in ("a:take", "a:take", "b:take", "c:begin", "c:notice"):
                call(key)
    if not smoke:
        summary["saved"] = sorted(
            f.name
            for f in TRACE.parent.glob("verified-*")
            if f.is_file() and f.stat().st_mode & 0o777 == 0o600
        )
        summary["between"] = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "/lab/" + KIT,
                    "fixture",
                    "/tmp/trial/f",
                    "stop",
                ],
                timeout=6,
            )
        )
        with gateway() as request:
            for key in (
                "a:tick",
                "a:take",
                "b:notice",
                "b:tick",
                "b:take",
                "d:take",
                "d:tick",
                "d:take",
                "e:take",
                "e:take",
                "f:take",
                "f:take",
                "g:take",
                "g:take",
            ):
                call(key)
            wait_for("c")
            for key in ("c:take", "c:take", "c:tick", "a:stop", "a:tick", "a:take"):
                call(key)
        summary["left"] = sorted(
            f.name
            for f in TRACE.parent.iterdir()
            if f.name.startswith(("verified-", "pending-"))
        )
    summary["trace"] = trace()
    return summary


def verify(data, *, smoke=False):
    from .skill_openclaw import VERSION

    require(re.fullmatch(r"v\d+\.\d+\.\d+", data.get("node", "")))
    require(re.fullmatch(r"\d+\.\d+\.\d+", data.get("python", "")))
    expected = {
        "interfaces": ["lo"],
        "node": data["node"],
        "python": data["python"],
        "openclaw": VERSION,
        "plugin": {
            k: hashlib.sha256(
                (ROOT / "optional/nativehost" / k).read_bytes()
            ).hexdigest()
            for k in PLUGIN
        },
        "unauthenticated": 401,
        "invalid": 400,
        "calls": [["a:take", {"candidates": []}]],
        "trace": [["start", 1, []]],
    }
    if smoke:
        expected["trace"].append(["stop", True, []])
    else:
        from tools.nativewatch_kit import package

        expected["kit"] = hashlib.sha256(package()).hexdigest()
        expected["saved"] = ["verified-e", "verified-f", "verified-g"]
        expected["between"] = {
            "state": "stopped",
            "next": None,
            "alerts": [],
            "reads": 0,
            "spent": 0,
        }
        expected["left"] = []
        build_expected(expected["calls"], expected["trace"])
    require(json.dumps(expected, sort_keys=True) == json.dumps(data, sort_keys=True))


def build_expected(calls, trace):
    candidate = {"number": 1, "sku": "LEAD-B", "total": 100000}

    def take(watch, found=False):
        calls.append([watch + ":take", {"candidates": [candidate] if found else []}])

    def job(watch, action, state, *, internal=False):
        counts = {
            "regular": [1, 0, 0],
            "moved": [1, 0, 0],
            "unchanged": [1, 0, 0],
            "checked": [2, 1, 1],
            "done": [2, 1, 0],
            "revoked": [0, 0, 0],
            "stopped": [0, 0, 0],
        }
        trace.append([watch, action, state, *counts[state]])
        if state != "checked" and not internal:
            calls.append([watch + ":" + action, {"state": state}])

    for watch in "abdefg":
        job(watch, "begin", "regular")
        job(watch, "notice", "moved")
        if watch == "a":
            job(watch, "notice", "unchanged")
        if watch == "b":
            job(watch, "stop", "stopped")
    for watch in "adefg":
        job(watch, "tick", "checked")
    take("a", True)
    take("a")
    take("b")
    job("c", "begin", "regular")
    job("c", "notice", "moved")
    trace.extend([["stop", True, ["d"]], ["start", 1, ["c"]]])
    job("a", "tick", "done")
    take("a")
    job("b", "notice", "revoked")
    job("b", "tick", "revoked")
    take("b")
    take("d")
    job("d", "tick", "done")
    take("d")
    for watch in "efg":
        state = "revoked" if watch == "f" else "done"
        when = 1900000016000 if watch == "g" else 1900000008000
        job(watch, "tick", state, internal=True)
        trace.append([watch, "collect", state, when, 1900000016000, watch == "e"])
        take(watch, watch == "e")
        take(watch)
    job("c", "tick", "checked")
    take("c", True)
    take("c")
    job("c", "tick", "done")
    job("a", "stop", "stopped")
    job("a", "tick", "revoked")
    take("a")
    trace.append(["stop", True, []])


if __name__ == "__main__":
    if __file__ == "/lab/test.py":
        print(json.dumps(trial(sys.argv[1] == "smoke")))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        modes = parser.add_mutually_exclusive_group(required=True)
        for key in ("smoke", "measure", "save", "check"):
            modes.add_argument("--" + key, action="store_true")
        args = parser.parse_args()
        data = json.loads(OUTPUT.read_bytes()) if args.check else measure(args.smoke)
        if args.measure:
            print(json.dumps(data))
        verify(data, smoke=args.smoke)
        if args.save:
            OUTPUT.write_text(json.dumps(data, indent=2) + "\n")
        print(data["openclaw"], len(data["calls"]), len(data["trace"]))

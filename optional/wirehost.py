"""Run an OpenClaw service in a disposable network namespace with synthetic data only."""

import json
import os
import re
import secrets
import select
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ("index.mjs", "package.json", "openclaw.plugin.json")
ID = "offerwatch-wire"
PATH = "/plugins/offerwatch/wire"
ACTIONS = {"begin", "notice", "stop"}


def require(ok, reason="Unexpected isolated host result"):
    if not ok:
        raise ValueError(reason)


def sandbox(folder):
    from .skill_openclaw import VERSION, installed

    package = installed("openclaw").parent
    meta = json.loads((package / "package.json").read_bytes())
    require((meta["name"], meta["version"]) == ("openclaw", VERSION))
    mounts = [
        (Path("/usr"), "/usr"),
        (installed("node"), "/lab/node"),
        (package, "/lab/node_modules/openclaw"),
        (Path(__file__), "/lab/test.py"),
        *((ROOT / "optional/wirehost" / key, "/lab/plugin/" + key) for key in PLUGIN),
    ]
    require(
        folder.stat().st_mode & 0o777 == 0o700 and folder.resolve(strict=True) == folder
    )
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
    params.extend(["--bind", folder, "/wire"])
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
    ]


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
        conn = HTTPConnection("127.0.0.1", port, timeout=92)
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
                if request("probe") == (200, {"scheduler": 1}):
                    require(request("probe", auth=False)[0] == 401)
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


def valid(label, action, allowed):
    require(type(label) is str and re.fullmatch("[a-z0-9-]{1,128}", label))
    require(type(action) is str and action in allowed)


def project(data):
    state = data["state"]
    require(type(state) is str and re.fullmatch("[A-Za-z0-9_-]{1,64}", state))
    count = data["alerts"]
    require(type(count) is int and count in (0, 1))
    for key in ("next", "hide"):
        value = data.get(key)
        require(value is None or (type(value) is int and 0 < value < 2**53))
    return {
        "state": state,
        "alerts": count,
        "next": data["next"],
        "hide": data.get("hide"),
    }


class Server(socketserver.ThreadingUnixStreamServer):
    request_queue_size = 128
    daemon_threads = True


@contextmanager
def listen(path, receive):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(95)
            try:
                line = self.rfile.readline(1025)
                require(line.endswith(b"\n") and len(line) <= 1024)
                packet = json.loads(line)
                require(type(packet) is list and len(packet) == 2)
                result = receive(*packet)
            except (
                ValueError,
                OSError,
                HTTPException,
                TypeError,
                KeyError,
                RuntimeError,
            ):
                result = None
            self.wfile.write(json.dumps(result).encode() + b"\n")

    with Server(str(path), Handler) as listener:
        path.chmod(0o600)
        thread = threading.Thread(
            target=listener.serve_forever, args=(0.05,), daemon=True
        )
        thread.start()
        try:
            yield
        finally:
            listener.shutdown()
            thread.join()


def send(path, label, action):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(96)
        client.connect(str(path))
        client.sendall(json.dumps([label, action]).encode() + b"\n")
        with client.makefile("rb") as f:
            body = json.loads(f.readline(2048))
            require(body is not None, "Gateway could not complete callback")
            return project(body)


class Broker:
    def __init__(self, callback):
        self.callback = callback
        self.lock = threading.Lock()
        self.allowed = Counter()
        self.errors = []

    def call(self, label, action):
        valid(label, action, ACTIONS | {"tick", "display"})
        with self.lock:
            require(self.allowed[label, action] > 0, "No active authorization")
            self.allowed[label, action] -= 1
        try:
            result = self.callback(label, action)
            if action == "display":
                return {}
            data = project(result)
            with self.lock:
                self.allowed[label, "tick"] = int(
                    data["next"] is not None and action != "stop"
                )
                self.allowed[label, "display"] = int(
                    action == "tick" and data["alerts"] == 1
                )
            return data
        except Exception as error:
            with self.lock:
                self.errors.append(error)
            raise RuntimeError("Local callback failed") from error


@contextmanager
def host(callback):
    """Yield invoke(label, action) for begin, notice, stop. Other work is host-scheduled."""
    broker = Broker(callback)
    with tempfile.TemporaryDirectory(prefix="wire-", dir="/tmp") as temporary:
        folder = Path(temporary)

        def invoke(label, action):
            valid(label, action, ACTIONS)
            with broker.lock:
                broker.allowed[label, action] += 1
            try:
                return send(folder / "in.sock", label, action)
            except Exception:
                with broker.lock:
                    if broker.allowed[label, action]:
                        broker.allowed[label, action] -= 1
                raise

        with (
            listen(folder / "out.sock", broker.call),
            subprocess.Popen(
                sandbox(folder), env={}, stdin=subprocess.PIPE, stdout=subprocess.PIPE
            ) as child,
        ):
            try:
                require(
                    select.select([child.stdout], [], [], 75)[0]
                    and child.stdout.readline() == b"ready\n",
                    "Private gateway not ready",
                )
                yield invoke
            finally:
                child.stdin.close()
                try:
                    child.wait(timeout=28)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            require(child.returncode == 0, "Private gateway did not close normally")
            if broker.errors:
                raise RuntimeError("Callback failed") from broker.errors[0]


def inside():
    os.umask(0o077)
    require(
        os.environ["HOME"] == "/tmp/home"
        and os.environ["OPENCLAW_STATE_DIR"] == "/tmp/state"
    )
    require(
        Path.cwd() == Path("/tmp/workspace") and socket.if_nameindex() == [(1, "lo")]
    )
    with gateway() as request:

        def relay(label, action):
            valid(label, action, ACTIONS)
            status, result = request(label + ":" + action)
            require(status == 200)
            return project(result)

        with listen(Path("/wire/in.sock"), relay):
            print("ready", flush=True)
            sys.stdin.buffer.read(1)


def millis():
    return time.time_ns() // 1000000


def smoke():
    ready = threading.Event()
    events = []
    times = {}

    def callback(label, action):
        now = millis()
        events.append((label, action, now))
        if action == "display":
            ready.set()
            return {}
        due = (
            now + ({"begin": 1200, "notice": 300}.get(action, 0))
            if action in ("begin", "notice")
            else None
        )
        if due:
            times[label] = due
        return {
            "state": "ok",
            "alerts": int(action == "tick"),
            "next": due,
            "hide": None,
        }

    before = millis()
    with host(callback) as invoke:
        started = millis()
        invoke("a", "begin")
        invoke("a", "notice")
        invoke("b", "begin")
        invoke("b", "stop")
        require(ready.wait(5), "No scheduled display")
        time.sleep(1.25)
    require(
        [(k, a) for k, a, _ in events if a in ("tick", "display")]
        == [("a", "tick"), ("a", "display")]
    )
    print(
        {
            "startup_ms": started - before,
            "tick_ms": events[-2][-1] - times["a"],
            "display_ms": events[-1][-1] - times["a"],
            "events": events,
        }
    )


def batch():
    """Simultaneous deadlines, two-step ticks and cancellations with a synthetic worker."""
    from concurrent.futures import ThreadPoolExecutor

    lock = threading.Lock()
    events = {}
    delays = {"tick": [], "display": []}
    active = peak = 0

    def callback(label, action):
        nonlocal active, peak
        kind = label.split("-")[0]
        with lock:
            steps = events.setdefault(label, [])
            steps.append(action)
            second = steps.count("tick") == 2
            if action in delays:
                due = base + (1000 if kind == "later" else 600 if second else 0)
                delays[action].append(millis() - due)
            if action == "tick":
                active += 1
                peak = max(peak, active)
        if action == "display":
            return {}
        count = 0
        when = None
        if action == "begin":
            when = base + (1200 if kind == "sooner" else 0)
        elif action == "notice" and kind in ("later", "sooner"):
            when = base + (1000 if kind == "later" else 0)
        elif action == "tick":
            time.sleep(0.15)
            with lock:
                active -= 1
            if kind == "chain" and not second:
                when = base + 600
            else:
                count = int(kind != "quiet")
        return {
            "state": "ok",
            "alerts": count,
            "next": when,
            "hide": None,
            "private": "discard",
        }

    plans = {
        "sooner": ["begin", "notice", "notice", "tick", "display"],
        "later": ["begin", "notice", "tick", "display"],
        "chain": ["begin", "tick", "tick", "display"],
        "quiet": ["begin", "tick"],
        "cancel": ["begin", "notice"],
        "stop": ["begin", "stop"],
    }
    expected = {
        kind + "-" + str(i): steps for i in range(4) for kind, steps in plans.items()
    }

    def arm(label):
        for action in expected[label]:
            if action in ACTIONS:
                require("private" not in invoke(label, action))

    started = millis()
    with host(callback) as invoke:
        startup = millis() - started
        base = millis() + 3000
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(arm, expected))
        armed = millis() - base
        time.sleep(max(0, (base + 2400 - millis()) / 1000))
    require(events == expected, "Mismatch in callback sequence")
    print(
        json.dumps(
            {
                "startup_ms": startup,
                "armed_ms": armed,
                "labels": len(expected),
                "peak": peak,
                "delay_ms": {k: sorted(v) for k, v in delays.items()},
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    if __file__ == "/lab/test.py":
        inside()
    elif sys.argv[1:] == ["--batch"]:
        batch()
    else:
        smoke()

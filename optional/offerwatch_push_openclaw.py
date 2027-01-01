"""Observe a real, isolated OpenClaw agent turn at a loopback model double.

Run with --self-test, --self-test-all, or exchange JSON lines over stdin/stdout.
The ingress relay exposes one loopback port and crosses the network namespace
only through private pipes. No personal gateway, channel, or model is used.
"""

import argparse
import http.client
import json
import os
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOCAL = "127.0.0.1"
VERSION = "2026.12.12"


def emit(**data):
    print(json.dumps(data), flush=True)


class Quiet(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


def gateway():
    if (
        __file__ != "/lab/fixture.py"
        or [name for _, name in socket.if_nameindex()] != ["lo"]
        or Path.cwd() != Path("/tmp/run")
    ):
        raise RuntimeError("Expected disposable loopback namespace")
    turns = queue.Queue()

    class Model(Quiet):
        def do_POST(self):
            if self.path != "/v1/chat/completions":
                return self.reply(404, {})
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            turns.put(body["messages"])
            base = {
                "id": "chatcmpl-local",
                "model": "receipt",
                "created": int(time.time()),
            }
            if not body.get("stream"):
                return self.reply(
                    200,
                    dict(
                        base,
                        object="chat.completion",
                        choices=[
                            {
                                "index": 0,
                                "message": {
                                    "role": "assistant",
                                    "content": "Received.",
                                },
                                "finish_reason": "stop",
                            }
                        ],
                    ),
                )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for delta, reason in [
                ({"role": "assistant", "content": "Received."}, None),
                ({}, "stop"),
            ]:
                chunk = dict(
                    base,
                    object="chat.completion.chunk",
                    choices=[{"index": 0, "delta": delta, "finish_reason": reason}],
                )
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")

    model = ThreadingHTTPServer((LOCAL, 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    port = 19291  # private namespace
    token = secrets.token_hex(32)
    config = {
        "gateway": {
            "mode": "local",
            "bind": "loopback",
            "port": port,
            "auth": {"mode": "token", "token": secrets.token_hex(32)},
            "controlUi": {"enabled": False},
        },
        "hooks": {
            "enabled": True,
            "token": token,
            "path": "/hooks",
            "allowedAgentIds": ["main"],
            "allowRequestSessionKey": False,
        },
        "models": {
            "providers": {
                "vllm": {
                    "baseUrl": f"http://127.0.0.1:{model.server_port}/v1",
                    "apiKey": "local",
                    "api": "openai-completions",
                    "models": [
                        {
                            "id": "receipt",
                            "name": "Local receipt fixture",
                            "contextWindow": 128000,
                            "maxTokens": 1024,
                        }
                    ],
                }
            }
        },
        "agents": {
            "defaults": {
                "model": {"primary": "vllm/receipt"},
                "workspace": "/tmp/run",
                "skipBootstrap": True,
                "heartbeat": {"every": "0m"},
            }
        },
        "tools": {"deny": ["*"]},
        "discovery": {"mdns": {"mode": "off"}},
        "update": {"checkOnStart": False},
    }
    Path("/tmp/config.json").write_text(json.dumps(config))
    log = Path("/tmp/log")
    with log.open("wb") as logs:
        proc = subprocess.Popen(
            ["/lab/node", "/lab/openclaw/openclaw.mjs", "gateway", "run"],
            stdin=subprocess.DEVNULL,
            stdout=logs,
            stderr=logs,
        )
    try:
        end = time.monotonic() + 60
        while time.monotonic() < end and proc.poll() is None:
            try:
                ready = http.client.HTTPConnection(LOCAL, port, timeout=2)
                ready.request("GET", "/readyz")
                status = ready.getresponse().status
                ready.close()
                if status == 200:
                    break
                time.sleep(0.2)
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("Gateway did not start")
        emit(token=token)
        for line in sys.stdin:
            request = json.loads(line)
            connection = http.client.HTTPConnection(LOCAL, port, timeout=20)
            connection.request(
                "POST",
                "/hooks/agent",
                body=json.dumps(request["body"]).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + token,
                    "Idempotency-Key": request["key"],
                },
            )
            response = connection.getresponse()
            result = json.load(response)
            connection.close()
            emit(
                status=response.status,
                admission={"ok": result.get("ok"), "runId": result.get("runId")},
            )
            if response.status != 200:
                raise RuntimeError("Gateway refused turn")
            messages = turns.get(timeout=35)
            raw = request["body"]["message"].splitlines()[-1]
            user = json.dumps(
                [m["content"] for m in messages if m["role"] == "user"],
                ensure_ascii=False,
            )
            if (
                raw not in user.replace('\\"', '"')
                or token in user
                or "ceiling" in user
            ):
                raise RuntimeError("Receipt or privacy mismatch")
            alert = json.loads(raw)
            emit(
                received=True,
                host="OpenClaw",
                version=VERSION,
                model="loopback fixture",
                alert=alert,
            )
    except Exception:
        # Private namespace has only disposable secrets. Redact before diagnostics.
        import re

        print(
            re.sub(
                r"[0-9a-f]{32,}", "[redacted]", log.read_text(errors="replace")[-1800:]
            ),
            file=sys.stderr,
        )
        raise
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def sandbox():
    def tool(name):
        command = shutil.which(name)
        if command is None:
            raise RuntimeError(f"Missing {name}")
        return Path(command).resolve()

    package = tool("openclaw").parent
    metadata = json.loads((package / "package.json").read_text())
    if metadata["name"] != "openclaw" or metadata["version"] != VERSION:
        raise RuntimeError("Expected pinned OpenClaw")
    env = {
        "HOME": "/tmp/home",
        "PATH": "/lab:/usr/bin:/bin",
        "OPENCLAW_STATE_DIR": "/tmp/state",
        "OPENCLAW_CONFIG_PATH": "/tmp/config.json",
        "OPENCLAW_DISABLE_BONJOUR": "1",
        "OPENCLAW_NO_RESPAWN": "1",
        "LANG": "C.UTF-8",
        "TMPDIR": "/tmp",
    }
    args = [
        tool("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-all",
        "--clearenv",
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
        "--dir",
        "/tmp/home",
        "--dir",
        "/tmp/run",
        "--dir",
        "/tmp/state",
        "--chdir",
        "/tmp/run",
        "--ro-bind",
        tool("node"),
        "/lab/node",
        "--ro-bind",
        package,
        "/lab/openclaw",
        "--ro-bind",
        Path(__file__).resolve(),
        "/lab/fixture.py",
    ]
    for key, value in env.items():
        args.extend(["--setenv", key, value])
    return args + [
        "/usr/bin/python3",
        "-I",
        "-B",
        "-S",
        "-u",
        "/lab/fixture.py",
        "--inner",
    ]


def sample_alerts(all_types):
    offer = {
        "merchant": "demo",
        "sku": "Q",
        "currency": "KRW",
        "version": 2,
        "total": 700000,
    }
    yield offer
    if all_types:
        yield {**offer, "kind": "restock"}
        yield {
            "kind": "state",
            "subject": "build-42",
            "status": "succeeded",
            "version": 2,
        }


def fixture(self_test, all_types=False):
    proc = subprocess.Popen(
        sandbox(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    receipts = queue.Queue()
    lock = threading.Lock()
    try:
        token = json.loads(proc.stdout.readline())["token"]

        class Relay(Quiet):
            def do_POST(self):
                self.connection.settimeout(5)
                if (
                    self.path != "/hooks/agent"
                    or self.headers.get("Authorization") != "Bearer " + token
                ):
                    return self.reply(403, {})
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 2048:
                    return self.reply(400, {})
                body = json.loads(self.rfile.read(size))
                with lock:
                    print(
                        json.dumps(
                            {"body": body, "key": self.headers["Idempotency-Key"]}
                        ),
                        file=proc.stdin,
                        flush=True,
                    )
                    result = json.loads(proc.stdout.readline())
                    self.reply(result["status"], result["admission"])
                    self.wfile.flush()
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_WR)
                    proof = json.loads(proc.stdout.readline())
                    emit(**proof)
                    if self_test:
                        receipts.put(proof)

        with ThreadingHTTPServer((LOCAL, 0), Relay) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            if self_test:
                adapter = (
                    Path(__file__).resolve().parents[1]
                    / "integrations/push/openclaw.cjs"
                )
                for alert in sample_alerts(all_types):
                    subprocess.run(
                        [
                            "node",
                            "-e",
                            (
                                "require(process.argv[1]).wake(JSON.parse(process.argv[2]))"
                                ".then(x=>{if(!x.admitted) throw Error()})"
                            ),
                            adapter,
                            json.dumps(alert),
                        ],
                        env={
                            "PATH": os.environ["PATH"],
                            "OW_OPENCLAW_PORT": str(server.server_port),
                            "OW_OPENCLAW_TOKEN": token,
                        },
                        timeout=25,
                        check=True,
                    )
                    proof = receipts.get(timeout=40)
                    if not proof["received"] or proof["alert"] != alert:
                        raise RuntimeError("Agent receipt mismatch")
            else:
                emit(port=server.server_port, token=token)
                for line in sys.stdin:
                    if json.loads(line).get("stop"):
                        break
            server.shutdown()
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if proc.returncode:
            raise RuntimeError("Isolated OpenClaw failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inner", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--self-test-all", action="store_true")
    options = parser.parse_args()
    if options.inner:
        gateway()
    else:
        fixture(options.self_test or options.self_test_all, options.self_test_all)

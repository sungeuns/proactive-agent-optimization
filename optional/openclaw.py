"""Exercise an isolated OpenClaw Gateway with synthetic events and a local model fixture.

Run from the repository root using python3 -B -m optional.openclaw.
No gateway settings, channels or accounts are imported from the user's environment.
"""

import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import require
from pao.demo import offer
from pao.http import Lab

LOCAL = "127.0.0.1"
MODEL = "receipt-fixture"
MESSAGE = "PAO_VERIFIED_V1 Q KRW 650000 stock=true. Reply PAO_SEEN. No action."
REPLY = "PAO_SEEN"


class ModelFixture(BaseHTTPRequestHandler):
    """A chat-completions stub. It records counts and checks a fixed synthetic input."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        if (
            self.path != "/v1/chat/completions"
            or not 0 < n < 4_000_000
            or self.headers.get("Authorization") != "Bearer " + self.server.key
        ):
            self.send_error(400)
            return
        request = json.loads(self.rfile.read(n))
        messages = json.dumps(request["messages"])
        self.server.calls.append(
            {
                "verified_offer": MESSAGE in messages,
                "private_budget_absent": "700000" not in messages,
                "no_tools": not bool(request.get("tools")),
            }
        )
        respond(self, request, MODEL, REPLY)


def respond(self, request, model, response):
    """Encode a completed response in the gateway's requested wire format."""
    data = {"id": "receipt-1", "created": int(time.time()), "model": model}
    if request.get("stream"):
        kind = "text/event-stream"
        data["object"] = "chat.completion.chunk"
        parts = []
        for delta, stop in [
            ({"role": "assistant", "content": response}, None),
            ({}, "stop"),
        ]:
            data["choices"] = [{"index": 0, "delta": delta, "finish_reason": stop}]
            parts.append("data: " + json.dumps(data) + "\n\n")
        body = ("".join(parts) + "data: [DONE]\n\n").encode()
    else:
        kind = "application/json"
        data["object"] = "chat.completion"
        data["choices"] = [
            {
                "index": 0,
                "message": {"role": "assistant", "content": response},
                "finish_reason": "stop",
            }
        ]
        body = json.dumps(data).encode()
    self.send_response(200)
    self.send_header("Content-Type", kind)
    self.send_header("Content-Length", str(len(body)))
    self.end_headers()
    self.wfile.write(body)


def call(port, method, path, payload=None, headers=None, timeout=45):
    conn = HTTPConnection(LOCAL, port, timeout=timeout)
    try:
        conn.request(
            method,
            path,
            body=None if payload is None else json.dumps(payload),
            headers=headers or {},
        )
        response = conn.getresponse()
        return response.status, response.read(100000)
    finally:
        conn.close()


def launch_config(root, port, token, model):
    model_id = getattr(model, "model_id", MODEL)
    path = root / "openclaw.json"
    config = {
        "gateway": {
            "mode": "local",
            "bind": "loopback",
            "port": port,
            "auth": {"mode": "token", "token": secrets.token_hex(32)},
            "controlUi": {"enabled": False},
        },
        "update": {"checkOnStart": False},
        "browser": {"enabled": False},
        "agents": {
            "defaults": {
                "workspace": str(root / "workspace"),
                "skipBootstrap": True,
                "heartbeat": {"every": "0m"},
                "model": {"primary": "lab/" + model_id},
            }
        },
        "tools": {
            "profile": "minimal",
            "toolSearch": False,
            "codeMode": False,
            "deny": ["*", "group:openclaw", "session_status"],
        },
        "models": {
            "mode": "replace",
            "providers": {
                "lab": {
                    "api": "openai-completions",
                    "baseUrl": f"http://{LOCAL}:{model.server_port}/v1",
                    "apiKey": model.key,
                    "models": [
                        {
                            "id": model_id,
                            "name": model_id,
                            "reasoning": False,
                            "input": ["text"],
                            "contextWindow": 65536,
                            "maxTokens": 1024,
                        }
                    ],
                }
            },
        },
        "hooks": {
            "enabled": True,
            "token": token,
            "path": "/hooks",
            "allowedAgentIds": ["main"],
            "allowRequestSessionKey": False,
        },
        "logging": {"file": str(root / "gateway.log")},
    }
    path.write_text(json.dumps(config), encoding="utf-8")
    path.chmod(0o600)
    return path


@contextmanager
def isolated_gateway(root, model):
    binary = shutil.which("openclaw")
    require(binary and os.name == "posix", "Need the OpenClaw CLI on POSIX")
    with socket.socket() as candidate:
        candidate.bind((LOCAL, 0))
        port = candidate.getsockname()[1]
    token = secrets.token_hex(32)
    config = launch_config(root, port, token, model)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(root),
        "TMPDIR": str(root),
        "OPENCLAW_HOME": str(root),
        "OPENCLAW_STATE_DIR": str(root / "state"),
        "OPENCLAW_CONFIG_PATH": str(config),
        "OPENCLAW_PROFILE": "pao-lab",
        "OPENCLAW_SKIP_CHANNELS": "1",
        "OPENCLAW_NO_AUTO_UPDATE": "1",
        "OPENCLAW_DISABLE_BONJOUR": "1",
        "DO_NOT_TRACK": "1",
        "NO_COLOR": "1",
        "LANG": "C.UTF-8",
    }
    output = root / "gateway-stdout.log"
    with output.open("wb") as log:
        proc = subprocess.Popen(
            [binary, "gateway", "run", "--port", str(port), "--bind", "loopback"],
            cwd=root,
            stdout=log,
            stderr=log,
            env=env,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            end = time.monotonic() + 140
            while time.monotonic() < end and proc.poll() is None:
                try:
                    # A live socket can answer health probes while agent hooks still
                    # reject work. Wait for readiness without submitting a hook.
                    if call(port, "GET", "/readyz", timeout=2)[0] == 200:
                        break
                except (OSError, HTTPException):
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Isolated Gateway did not become healthy")
            yield port, token
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=5)


def fire(port, token, key, message, *, timeout=45):
    payload = {
        "agentId": "main",
        "name": "PAO lab",
        "message": message,
        "deliver": False,
        "waitForCompletion": True,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + token,
        "Idempotency-Key": key,
    }
    status, raw = call(port, "POST", "/hooks/agent", payload, headers, timeout=timeout)
    require(status == 200, f"unexpected hook status {status}")
    answer = json.loads(raw)
    done = answer.get("completion", {})
    require(
        answer.get("ok") is True
        and answer.get("runId")
        and done.get("status") == "ok"
        and done.get("delivered") is False
        and done.get("replyDisposition") == "visible"
        and not done.get("deliveryError"),
        "unverified or failed local agent turn",
    )
    return answer["runId"]


class LocalRelay(Lab):
    """Queue an agent turn only after a new personal inbox decision."""

    def __init__(self, folder):
        super().__init__(folder, auto=False)
        self.admitted = set()
        self.stopped = set()
        self.pending = []

    def revoke(self, sid):
        # A completed inbox receipt remains evidence. Cancel separate relay work.
        self.stopped.add(sid)
        super().revoke(sid)

    def consider(self, sid, msg):
        status, answer = super().consider(sid, msg)
        # Synchronous lab dispatch serializes these requests. This is a transient
        # bridge. The inbox is durable but this test relay is not a delivery queue.
        if status == 200 and sid not in self.admitted:
            for row in self.agent.receipts():
                if row["sub"] == sid and row["event_id"] == msg["eventId"]:
                    self.admitted.add(sid)
                    self.pending.append(row)
        return status, answer

    def drain(self, port, token):
        completed = []
        while self.pending:
            row = self.pending.pop(0)
            grant = self.agent.watch(row["sub"])
            if (
                row["sub"] in self.stopped
                or grant["state"] != "complete"
                or self.clock() >= min(grant["expires"], row["valid_until"])
            ):
                continue
            # The separate runtime never receives a stale stored price. This
            # conservative demo drops even a lower revisioned replacement.
            result = self.rpc(
                "tools/call",
                {"name": "get_offer", "arguments": {"sku": row["sku"]}},
                modern=True,
            )
            quote = result.get("structuredContent")
            if (
                result.get("isError") is not False
                or not quote
                or any(
                    quote.get(k) != row[k]
                    for k in (
                        "merchant",
                        "sku",
                        "version",
                        "currency",
                        "total",
                        "stock",
                        "valid_until",
                    )
                )
                or row["sub"] in self.stopped
                or self.clock() >= min(grant["expires"], row["valid_until"])
            ):
                continue
            # Only verified local, typed fields enter the model context.
            require(
                row["sku"] == "Q"
                and row["currency"] == "KRW"
                and row["stock"] is True
                and type(row["total"]) is int
                and 0 < row["total"] <= grant["ceiling"]
            )
            completed.append(self.forward(port, token, row))
        return completed

    def forward(self, port, token, row):
        message = f"PAO_VERIFIED_V1 Q KRW {row['total']} stock=true. Reply PAO_SEEN. No action."
        return fire(port, token, row["event_id"], message)


def exercise(root, model, port, token):
    with LocalRelay(root / "lab") as lab:
        require("events" in lab.rpc("server/discover")["capabilities"])
        require(
            "get_offer"
            in [t["name"] for t in lab.rpc("tools/list", modern=True)["tools"]]
        )
        lab.publish(offer(1))
        active = lab.watch(approved=True)
        revoked = lab.watch(approved=True)
        other = lab.watch(approved=True, ceiling=600000)
        lab.publish(offer(2, 800000))
        lab.flush()
        require(
            not lab.drain(port, token) and not lab.agent.receipts() and not model.calls
        )
        lab.publish(offer(3, 650000))
        lab.revoke(revoked)
        lab.flush()
        runs = lab.drain(port, token)
        rows = lab.agent.receipts()
        require(len(rows) == len(runs) == 1)
        row = rows[0]
        require(row["sub"] == active and row["total"] == 650000)
        require(lab.agent.watch(other)["state"] == "active")
        second = fire(port, token, row["event_id"], MESSAGE)
        require(runs[0] == second, "idempotency replay returned a different run")
        require(
            len(model.calls) == 1 and all(model.calls[0].values()),
            f"incorrect fixture input or count {model.calls}",
        )
        return {
            "gateway": "OpenClaw /hooks/agent",
            "model": "local deterministic stub",
            "signed_change_attempts": lab.counts["attempts"],
            "local_receipts": len(rows),
            "hook_posts": 2,
            "distinct_completed_runs": len({*runs, second}),
            "fixture_calls": len(model.calls),
            "same_run_on_replay": runs[0] == second,
            "delivery_enabled": False,
            **model.calls[0],
        }


def main():
    ignored = Path(__file__).resolve().parents[1] / "artifacts"
    ignored.mkdir(exist_ok=True)
    with (
        TemporaryDirectory(dir=ignored, prefix="gateway-") as folder,
        ThreadingHTTPServer((LOCAL, 0), ModelFixture) as model,
    ):
        model.calls = []
        model.key = secrets.token_hex(32)
        worker = threading.Thread(target=model.serve_forever, daemon=True)
        worker.start()
        try:
            root = Path(folder)
            with isolated_gateway(root, model) as (port, token):
                result = exercise(root, model, port, token)
        finally:
            model.shutdown()
            worker.join(timeout=3)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

"""Replay measured totals with a single read-only MCP tool in an isolated Gateway."""

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from optional import openclaw
from pao.core import require

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "results/woo-blind.json"
REPORT = ROOT / "results/woo-trigger-replay.json"
TOOL = "prices__quote"
JOB_TOOLS = TOOL
SCRIPT = """
const result = await MCP.prices.quote({});
const total = result.structuredContent?.total;
if (!Number.isSafeInteger(total) || total <= 0) throw new Error("No quote");
const fire = total <= 100000 && trigger.state?.total > 100000;
return {fire, state: {total}, ...(fire ? {message: "UTC KRW " + total} : {})};
"""


def amounts(data):
    result = [
        data[case]["audit"][sample]["total"]
        for case, sample in (
            ("prompt", "before"),
            ("shipping", "live"),
            ("prompt", "live"),
        )
    ]
    require(all(type(x) is int for x in result) and result == [140000, 104999, 90000])
    return result


def serve():
    for line in sys.stdin:
        req = json.loads(line)
        if "id" not in req:
            continue
        method = req["method"]
        params = req.get("params", {})
        response = {"jsonrpc": "2.0", "id": req["id"]}
        if method == "initialize":
            response["result"] = {
                "protocolVersion": params["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "prices", "version": "1.0.0"},
            }
        elif method == "tools/list":
            response["result"] = {
                "tools": [
                    {
                        "name": "quote",
                        "description": "Read the current synthetic KRW amount",
                        "inputSchema": {
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                        "annotations": {"readOnlyHint": True},
                    }
                ]
            }
        elif (
            method == "tools/call"
            and params.get("name") == "quote"
            and params.get("arguments", {}) == {}
        ):
            value = json.loads(Path("/tmp/ow-quote.json").read_text())
            require(type(value) is int and value > 0)
            response["result"] = {
                "content": [{"type": "text", "text": str(value)}],
                "structuredContent": {"total": value},
            }
        else:
            response["error"] = {"code": -32601, "message": "Unsupported"}
        print(json.dumps(response), flush=True)


class Stub(openclaw.ModelFixture):
    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        if (
            self.path != "/v1/chat/completions"
            or not 0 < size < 4000000
            or self.headers.get("Authorization") != "Bearer " + self.server.key
        ):
            self.send_error(400)
            return
        req = json.loads(self.rfile.read(size))
        text = json.dumps(req["messages"])
        schemas = [t.get("function", {}).get("name") for t in req.get("tools", [])]
        ok = schemas == [TOOL] and "UTC KRW 90000" in text and "104999" not in text
        if not ok:
            print(
                "Unexpected request",
                len(schemas),
                schemas == [TOOL],
                "UTC KRW 90000" in text,
                "104999" in text,
                file=sys.stderr,
            )
        self.server.calls.append(ok)
        self.server.called_ms = time.time_ns() // 1000000
        if not ok:
            self.send_error(400)
            return
        openclaw.respond(self, req, openclaw.MODEL, openclaw.REPLY)


def replay(root, port, model, quotes):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(root),
        "TMPDIR": str(root),
        "OPENCLAW_HOME": str(root),
        "OPENCLAW_STATE_DIR": str(root / "state"),
        "OPENCLAW_CONFIG_PATH": str(root / "openclaw.json"),
        "OPENCLAW_PROFILE": "pao-lab",
        "OPENCLAW_SKIP_CHANNELS": "1",
        "OPENCLAW_NO_AUTO_UPDATE": "1",
        "OPENCLAW_DISABLE_BONJOUR": "1",
        "NO_COLOR": "1",
        "LANG": "C.UTF-8",
    }

    def cli(op, *args, script=""):
        proc = subprocess.run(
            ["openclaw", "automations", op, "--port", str(port), "--json", *args],
            env=env,
            cwd=root,
            text=True,
            input=script,
            capture_output=True,
            timeout=35,
            check=False,
        )
        require(proc.returncode == 0, "Isolated CLI failed")
        return json.loads(proc.stdout)

    def publish(total):
        pending = Path("/tmp/ow-pending")
        pending.write_text(json.dumps(total))
        pending.replace("/tmp/ow-quote.json")

    live = quotes is None
    if live:
        pipe = Path("/feed/amount")
        require(pipe.is_fifo())
        Path("/tmp/ow-quote.json").symlink_to(pipe)
    else:
        publish(quotes[0])
    job = cli(
        "add",
        "--name",
        "Fixture replay",
        "--agent",
        "main",
        "--every",
        "30s",
        "--session",
        "isolated",
        "--message",
        "Acknowledge the amount.",
        "--trigger-script",
        "-",
        "--tools",
        JOB_TOOLS,
        "--no-deliver",
        script=SCRIPT,
    )
    deadline = time.monotonic() + 130
    samples = []
    amounts_read = []
    while time.monotonic() < deadline:
        state = cli("get", job["id"])
        require(
            state["delivery"]["mode"] == "none"
            and state["payload"]["toolsAllow"] == [JOB_TOOLS]
        )
        status = state["state"]
        if status.get("lastError"):
            err = status["lastError"]
            tags = [
                k
                for k in (
                    "MCP",
                    "undefined",
                    "quote",
                    "unavailable",
                    "allowed",
                    "tools",
                    "timeout",
                    "No quote",
                    "denied",
                    "failed",
                    "400",
                    "runtime",
                )
                if k in err
            ]
            raise RuntimeError("Condition error: " + str(tags))
        current = status.get("triggerState", {}).get("total")
        changed = type(current) is int and (
            not amounts_read or current != amounts_read[-1]
        )
        if (live and changed) or (not live and current == quotes[len(samples)]):
            amounts_read.append(current)
            samples.append(len(model.calls))
            print(
                f"Observed {len(samples)} prices, {len(model.calls)} calls",
                file=sys.stderr,
            )
            if live and len(samples) == 3:
                return {
                    "states": amounts_read,
                    "counts": samples,
                    "calls": model.calls,
                    "called_ms": getattr(model, "called_ms", None),
                }
            if not live and len(samples) == len(quotes):
                return samples
            if not live:
                publish(quotes[len(samples)])
        time.sleep(2)
    raise RuntimeError("Price checks did not complete")


def summary(quotes, counts, calls):
    require(
        quotes == [140000, 104999, 90000] and counts == [0, 0, 1] and calls == [True]
    )
    return {
        "source": "woo-blind.json",
        "observed_krw": quotes,
        "cumulative_provider_requests": counts,
        "tool": TOOL,
        "model_schema": TOOL,
        "provider_tool_calls": 0,
        "delivery": False,
        "live_store_reads": 0,
    }


def inside(quotes):
    require([n for _, n in socket.if_nameindex()] == ["lo"])
    original = openclaw.launch_config

    def config(*args):
        path = original(*args)
        cfg = json.loads(path.read_bytes())
        cfg["hooks"] = {"enabled": False}
        cfg["tools"] = {"allow": [TOOL], "toolSearch": False, "codeMode": False}
        cfg["models"]["providers"]["lab"]["models"][0]["compat"] = {
            "supportsTools": True
        }
        cfg["mcp"] = {
            "servers": {
                "prices": {
                    "command": "/usr/bin/python3",
                    "args": ["-B", "-m", "optional.woo.trigger_replay", "--serve"],
                    "cwd": "/work",
                    "toolFilter": {"include": ["quote"]},
                }
            }
        }
        path.write_text(json.dumps(cfg))
        return path

    with (
        tempfile.TemporaryDirectory(dir="/tmp") as folder,
        ThreadingHTTPServer((openclaw.LOCAL, 0), Stub) as model,
    ):
        model.calls = []
        model.key = secrets.token_hex(32)
        worker = threading.Thread(target=model.serve_forever, daemon=True)
        worker.start()
        root = Path(folder)
        try:
            with (
                patch.object(openclaw, "launch_config", config),
                openclaw.isolated_gateway(root, model) as (port, _),
            ):
                counts = replay(root, port, model, quotes)
        finally:
            model.shutdown()
            worker.join(timeout=3)
    if quotes is None:
        return counts
    return summary(quotes, counts, model.calls)


def sandbox(*, source=None):
    node = Path(shutil.which("openclaw")).absolute().parent.parent
    cmd = [
        "bwrap",
        "--die-with-parent",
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
        "--ro-bind",
        str(node),
        "/node",
    ]
    for item in ("pao", "optional/openclaw.py", "optional/woo/trigger_replay.py"):
        cmd.extend(["--ro-bind", str(ROOT / item), "/work/" + item])
    if source is not None:
        require(
            not source.is_symlink()
            and list(source.iterdir()) == [source / "amount"]
            and (source / "amount").is_fifo()
            and not (source / "amount").is_symlink()
        )
        cmd.extend(["--ro-bind", str(source), "/feed"])
    cmd.extend(
        [
            "--chdir",
            "/work",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "PATH",
            "/node/bin:/usr/bin:/bin",
            "--",
            "python3",
            "-B",
            "-c",
            "from optional.woo.trigger_replay import inside,sys,json;print(json.dumps(inside(json.load(sys.stdin))))"
            if source is None
            else "from optional.woo.trigger_replay import inside,json;print(json.dumps(inside(None)))",
        ]
    )
    return cmd


def measure():
    quotes = amounts(json.loads(SOURCE.read_bytes()))
    cmd = sandbox()
    return json.loads(
        subprocess.run(
            cmd,
            input=json.dumps(quotes).encode(),
            stdout=subprocess.PIPE,
            check=True,
            timeout=345,
        ).stdout
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.serve:
        require([n for _, n in socket.if_nameindex()] == ["lo"])
        serve()
    else:
        result = json.dumps(measure(), sort_keys=True, indent=2) + "\n"
        if args.save:
            REPORT.write_text(result)
        else:
            print(result, end="")

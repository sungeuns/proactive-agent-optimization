"""Exercise three natural OpenClaw condition checks in a loopback-only Linux namespace."""

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from optional.openclaw import LOCAL, MESSAGE, ModelFixture, isolated_gateway
from pao.core import require

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "results/woo-trigger.json"
INTERVAL = 30
# A synthetic sequence tests the scheduler only. It cannot measure discovery.
SCRIPT = """
const tick = (trigger.state?.tick ?? 0) + 1;
const fire = tick === 2;
return {fire, state: {tick}, ...(fire ? {message: FIXTURE_MESSAGE} : {})};
""".replace("FIXTURE_MESSAGE", json.dumps(MESSAGE))


def observe(root, port, model):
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
        "DO_NOT_TRACK": "1",
        "NO_COLOR": "1",
        "LANG": "C.UTF-8",
    }

    def cli(command, *args, source=""):
        process = subprocess.run(
            ["openclaw", "automations", command, "--port", str(port), "--json", *args],
            cwd=root,
            env=env,
            input=source,
            capture_output=True,
            text=True,
            timeout=42,
            check=False,
        )
        if process.returncode:
            raise RuntimeError(f"Isolated automation {command} failed")
        return json.loads(process.stdout)

    added = cli(
        "add",
        "--agent",
        "main",
        "--name",
        "Synthetic price check",
        "--every",
        f"{INTERVAL}s",
        "--session",
        "isolated",
        "--tools",
        "",
        "--trigger-script",
        "-",
        "--message",
        "Acknowledge the test price.",
        "--no-deliver",
        source=SCRIPT,
    )
    job_id = added["id"]
    deadline = time.monotonic() + 150
    samples = []
    while time.monotonic() < deadline:
        job = cli("get", job_id)
        require(job["id"] == job_id and job["enabled"] is True, "Missing schedule")
        require(job["delivery"]["mode"] == "none", "Unexpected delivery")
        require(job["payload"]["toolsAllow"] == [], "Unexpected tool policy")
        state = job["state"]
        tick = state.get("triggerState", {}).get("tick", 0)
        if tick > len(samples):
            require(tick == len(samples) + 1, "Missing observation")
            samples.append(len(model.calls))
            if tick == 3:
                break
        time.sleep(2)
    else:
        raise RuntimeError("Timed out waiting for natural evaluations")
    return samples


def summarize(version, samples, calls):
    require(re.fullmatch(r"[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,2}", version), "Bad version")
    require(
        samples == [0, 1, 1] and all(type(n) is int for n in samples),
        "Expected exactly one call at the second check",
    )
    require(
        calls
        == [
            {
                "verified_offer": True,
                "private_budget_absent": True,
                "no_tools": True,
            }
        ],
        "Unexpected provider input",
    )
    return {
        "openclaw": version,
        "provider": "local deterministic stub",
        "trigger": "synthetic tick counter",
        "interval_seconds": INTERVAL,
        "cumulative_requests": samples,
        "fixture_calls": len(calls),
        "expected_message_seen": True,
        "model_tools": False,
        "delivery_enabled": False,
        "merchant_reads": 0,
    }


def inside():
    require([n for _, n in socket.if_nameindex()] == ["lo"], "Need isolated loopback")
    package = Path(shutil.which("openclaw")).resolve().parent / "package.json"
    version = json.loads(package.read_text(encoding="utf8"))["version"]
    with (
        tempfile.TemporaryDirectory(dir="/tmp", prefix="ow-trigger-") as folder,
        ThreadingHTTPServer((LOCAL, 0), ModelFixture) as model,
    ):
        model.calls = []
        model.key = secrets.token_hex(32)
        thread = threading.Thread(target=model.serve_forever, daemon=True)
        thread.start()
        try:
            root = Path(folder)
            with isolated_gateway(root, model) as (port, _token):
                samples = observe(root, port, model)
        finally:
            model.shutdown()
            thread.join(timeout=3)
    return summarize(version, samples, model.calls)


def measure():
    # Expose the installed runtime and necessary Python sources read-only.
    cli = shutil.which("openclaw")
    require(cli and shutil.which("bwrap"), "Need OpenClaw and Bubblewrap")
    node = Path(cli).absolute().parent.parent
    require((node / "bin/node").is_file(), "Need node and openclaw in the same bin")
    command = [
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
        "--ro-bind",
        str(ROOT / "pao"),
        "/work/pao",
        "--ro-bind",
        str(ROOT / "optional/openclaw.py"),
        "/work/optional/openclaw.py",
        "--ro-bind",
        str(Path(__file__).resolve()),
        "/work/optional/woo/trigger.py",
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
        "from optional.woo.trigger import inside, json; print(json.dumps(inside()))",
    ]
    result = subprocess.run(command, check=True, stdout=subprocess.PIPE, timeout=390)
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = json.dumps(measure(), sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(text, encoding="utf8")
    elif args.check and text != REPORT.read_text(encoding="utf8"):
        raise SystemExit("Trigger outcome changed")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()

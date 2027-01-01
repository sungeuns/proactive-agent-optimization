"""Run the flash CLI through an isolated, explicitly invoked OpenClaw exec tool."""

import json
import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from select import select

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools/lantern_flash.py"
WORKER = Path(__file__).with_suffix(".cjs")
OPS = ("init", "accept", "pending", "ack", "withdraw")
LIMIT = 1 << 20


def versions():
    """Expected handshake for offline verification. No local runtimes are queried."""
    return {
        "openclaw": "2026.12.12",
        "node": "24.19.0",
        "python": "3.14.4",
        "interfaces": ["lo"],
        "readonly": True,
        "temporary_config": True,
        "tool": "exec",
        "selection": "explicit",
        "model_calls": 0,
        "live_gateway": False,
    }


def _sandbox():
    from .skill_openclaw import installed

    package = installed("openclaw").parent
    metadata = json.loads((package / "package.json").read_bytes())
    if (metadata["name"], metadata["version"]) != ("openclaw", versions()["openclaw"]):
        raise ValueError("Unexpected OpenClaw installation")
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
        "--tmpfs",
        "/tmp/workspace",
    ]
    for source, target in (
        (Path("/usr"), "/usr"),
        (installed("node"), "/lab/node"),
        (package, "/lab/openclaw"),
        (WORKER, "/lab/worker.cjs"),
        (CLI, "/tmp/workspace/tools/lantern_flash.py"),
    ):
        if source.resolve(strict=True) != source or (
            source in (CLI, WORKER) and not source.is_file()
        ):
            raise ValueError("Expected ordinary lab files")
        command.extend(["--ro-bind", source, target])
    command.extend(
        ["--remount-ro", "/tmp/workspace", "--chdir", "/tmp/workspace", "--clearenv"]
    )
    for key, value in {
        "HOME": "/tmp/home",
        "PATH": "/lab:/usr/bin",
        "LANG": "C.UTF-8",
        "OPENCLAW_STATE_DIR": "/tmp/state",
        "OPENCLAW_CONFIG_PATH": "/tmp/config.json",
        "OPENCLAW_NO_AUTO_UPDATE": "1",
        "OPENCLAW_SKIP_CHANNELS": "1",
    }.items():
        command.extend(["--setenv", key, value])
    return [*command, "--", "/lab/node", "/lab/worker.cjs"]


class _Host:
    """One sequential stream. Never retry a command after an uncertain result."""

    def __init__(self, proc):
        self.proc = proc
        self.reader = proc.stdout.fileno()
        self.writer = proc.stdin.fileno()
        os.set_blocking(self.writer, False)
        self.observed = self._read(time.monotonic() + 60)
        if self.observed != versions():
            raise ValueError("Unexpected isolated host metadata")

    def versions(self):
        return self.observed.copy()

    def _read(self, deadline):
        data = bytearray()
        while not data.endswith(b"\n"):
            if not select([self.reader], [], [], max(0, deadline - time.monotonic()))[
                0
            ]:
                raise TimeoutError("OpenClaw response timed out")
            block = os.read(self.reader, 65536)
            if not block or len(data) + len(block) > LIMIT:
                raise RuntimeError("Missing or oversized OpenClaw response")
            data.extend(block)
        if data.count(b"\n") != 1:
            raise ValueError("Unexpected output from OpenClaw")
        result = json.loads(data)
        if type(result) is not dict:
            raise ValueError("Expected an object from OpenClaw")
        return result

    def call(self, op, body):
        if op not in OPS:
            raise ValueError("Unsupported operation")
        packet = (
            json.dumps(
                {"op": op, "body": body},
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode()
            + b"\n"
        )
        if len(packet) > LIMIT:
            raise ValueError("Oversized request")
        deadline = time.monotonic() + 15
        try:
            remaining = memoryview(packet)
            while remaining:
                if not select(
                    [], [self.writer], [], max(0, deadline - time.monotonic())
                )[1]:
                    raise TimeoutError("OpenClaw request timed out")
                remaining = remaining[os.write(self.writer, remaining) :]
            return self._read(deadline)
        except Exception:
            self.proc.kill()
            raise


@contextmanager
def host():
    """Keep the temporary agent database across calls until this context closes."""
    with subprocess.Popen(
        _sandbox(), env={}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
    ) as proc:
        try:
            yield _Host(proc)
            proc.stdin.close()
            if proc.wait(timeout=8) or proc.stdout.read(1):
                raise RuntimeError("Unexpected OpenClaw exit")
        finally:
            if proc.poll() is None:
                proc.kill()

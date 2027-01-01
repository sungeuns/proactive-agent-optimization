"""Keep one foreground OpenClaw exec tool open for a bounded local exercise."""

import subprocess
from contextlib import contextmanager
from pathlib import Path

from . import lantern_flash_host as cold

STREAM = cold.ROOT / "tools/lantern_flash_stream.py"
WORKER = Path(__file__).with_suffix(".cjs")
versions = cold.versions


def _sandbox():
    # Reuse the pinned host isolation and wire protocol without changing its
    # global configuration. Mount the stream before the read-only remount.
    command = cold._sandbox()
    if any(p.resolve(strict=True) != p or not p.is_file() for p in (STREAM, WORKER)):
        raise ValueError("Expected ordinary lab files")
    index = command.index(cold.WORKER)
    if command[index - 1 : index + 2] != ["--ro-bind", cold.WORKER, "/lab/worker.cjs"]:
        raise ValueError("Unexpected sandbox worker")
    command[index] = WORKER
    insert = command.index("--remount-ro")
    command[insert:insert] = [
        "--ro-bind",
        STREAM,
        "/tmp/workspace/tools/lantern_flash_stream.py",
    ]
    return command


@contextmanager
def host():
    """EOF closes the private pipe, then the worker verifies exec completion."""
    with subprocess.Popen(
        _sandbox(), env={}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
    ) as proc:
        try:
            yield cold._Host(proc)
            proc.stdin.close()
            if proc.wait(timeout=12) or proc.stdout.read(1):
                raise RuntimeError("Unexpected OpenClaw stream exit")
        finally:
            if proc.poll() is None:
                proc.kill()

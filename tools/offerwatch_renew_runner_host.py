"""Trusted host adapter for one local child. No network, shell scripts or retries."""

import json
import subprocess
import sys
from pathlib import Path


class Receiver:
    def __init__(self, executable, ledger):
        self.command = [
            sys.executable,
            "-I",
            "-B",
            "-S",
            str(Path(executable).resolve(strict=True)),
        ]
        self.ledger = str(Path(ledger).absolute())
        self.process = None

    def register(self, first, budget, *, consent):
        if consent is not True or type(budget) is not int:
            raise ValueError("need permission and an integer limit")
        run = subprocess.run(
            [*self.command, "start", self.ledger, str(first), str(budget), "--consent"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            check=True,
            timeout=10,
        )
        return json.loads(run.stdout)

    def __enter__(self):
        if self.process is not None:
            raise RuntimeError("Already running")
        self.process = subprocess.Popen(
            [*self.command, "listen", self.ledger],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        return self

    def request(self, op, **payload):
        if not self.process:
            raise RuntimeError("Start a receiver first")
        wire = (
            json.dumps(
                {"op": op, **payload},
                ensure_ascii=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("ascii")
            + b"\n"
        )
        if len(wire) > 2**23 + 2048:
            raise ValueError("Oversized input")
        self.process.stdin.write(wire)
        self.process.stdin.flush()
        response = self.process.stdout.readline(2**17)
        if not response.endswith(b"\n"):
            raise RuntimeError("Missing reply")
        return json.loads(response)

    def __exit__(self, kind, value, tb):
        proc = self.process
        self.process = None
        if proc:
            with proc:
                proc.stdin.close()
                try:
                    status = proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise
                if not kind and status != 0:
                    raise RuntimeError("Receiver stopped unexpectedly")

    def crash(self):
        """Fault injection for a disposable, synthetic session."""
        if self.process is None:
            raise RuntimeError("Missing test child")
        proc = self.process
        self.process = None
        with proc:
            proc.kill()
            return proc.wait(timeout=3)

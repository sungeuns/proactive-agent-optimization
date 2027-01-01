"""Thread-safe local test shop. Produces no messages or network listeners."""

import itertools
import json
import subprocess
import threading
from concurrent.futures import Future
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "optional/catch_renew_crossing_woo_run.sh"
FILES = (
    SCRIPT,
    "optional/catch_renew_dropline_woo.py",
    "optional/catch_renew_dropline_woo_live.py",
    "optional/catch_renew_dropline_woo_lab.php",
    "optional/catch_renew_dropboard_woo_lab.php",
    "tools/offerwatch_renew_dropboard_woo.php",
    "optional/catch_renew_clerk_live.py",
    "optional/meter_probe.py",
    "optional/woo/runtime.py",
    "optional/woo/bootstrap.php",
    "optional/woo/patch.php",
)


def sources():
    return {f: sha256((ROOT / f).read_bytes()).hexdigest() for f in FILES}


def verify(op, r, price=None):
    if not isinstance(r, dict) or set(r) != (
        {"begin", "end", "amount"} | ({"html"} if op != "quote" else set())
    ):
        raise ValueError("Missing local shop observation")
    if not all(type(r[k]) is int for k in ("amount", "begin", "end")) or not (
        0 < r["begin"] <= r["end"] and 1 <= r["amount"] <= 999999999
    ):
        raise ValueError("Invalid local shop observation")
    if op == "save" and r["amount"] != price:
        raise ValueError("Mismatched saved amount")
    if op != "quote" and r["html"] != (
        '<span class="woocommerce-Price-amount amount"><bdi><span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">&#8361;</span>'
        + f"{r['amount']:,}</bdi></span>"
    ):
        raise ValueError("Unexpected price HTML")
    return r


class Merchant:
    def __init__(self, proc):
        self.proc = proc
        self.lock = threading.Lock()
        self.pending = {}
        self.ids = itertools.count(1)
        self.ready = Future()
        self.stopped = False
        self.thread = threading.Thread(target=self._collect, daemon=True)
        self.thread.start()

    def _collect(self):
        try:
            if self.proc.stdout.readline() != "ready\n":
                return
            self.ready.set_result(True)
            for line in self.proc.stdout:
                seq, result = json.loads(line)
                with self.lock:
                    future = self.pending.pop(seq)
                future.set_result(result)
        finally:
            if not self.ready.done():
                self.ready.set_exception(RuntimeError("Woo lab unavailable"))
            with self.lock:
                self.stopped = True
                for future in self.pending.values():
                    future.set_exception(RuntimeError("Woo lab stopped"))
                self.pending.clear()

    def _call(self, op, price=None):
        with self.lock:
            if self.stopped:
                raise RuntimeError("Woo lab stopped")
            seq = next(self.ids)
            f = self.pending[seq] = Future()
            self.proc.stdin.write(json.dumps([seq, op, price]) + "\n")
            self.proc.stdin.flush()
        return verify(op, f.result(timeout=75), price)

    def quote(self):
        return self._call("quote")

    def read(self):
        return self._call("read")

    def edit(self, amount):
        if type(amount) is not int or not 1 <= amount <= 999999999:
            raise ValueError("Invalid integer KRW amount")
        return self._call("save", amount)


@contextmanager
def shop():
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_crossing_woo_live",
            "optional.catch_renew_dropline_woo_live",
        )
    )
    with subprocess.Popen(
        ["sh", "-c", script, SCRIPT],
        cwd=ROOT,
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        bufsize=1,
    ) as proc:
        merchant = Merchant(proc)
        try:
            merchant.ready.result(timeout=120)
            yield merchant
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=90)
            except (BrokenPipeError, subprocess.TimeoutExpired):
                proc.kill()
                proc.wait()
            merchant.thread.join(5)
        if proc.returncode:
            raise RuntimeError("Woo lab shutdown failure")

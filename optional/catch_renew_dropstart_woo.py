"""OW-D scheduled Store API cart, for the local disposable DropStart study only."""

import argparse
import json
import subprocess
import threading
from contextlib import contextmanager
from hashlib import sha256

from . import catch_renew_dropgate_woo as gate
from .catch_renew_dropgate_woo import ROOT, integer

BASE = (120000, 1, 0)
DAY = 86400000
FILES = (
    "optional/catch_renew_dropstart_woo.py",
    "optional/catch_renew_dropstart_woo_live.py",
    "optional/catch_renew_dropstart_woo_worker.php",
)


def sources():
    return gate.sources() | {
        p: sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES
    }


def validate_schedule(data, args, relative):
    if set(data) != {
        "version",
        "armed",
        "open",
        "close",
        "price",
        "stock",
        "fee",
        "html",
    }:
        raise ValueError("schedule keys")
    integer(data["version"], 1, 10**8)
    at = integer(data["armed"], 1, 10**14)
    a, b = (at + args[3], at + args[3] + args[4]) if relative else args[3:]
    if [data[k] for k in ("price", "stock", "fee", "open", "close")] != [
        *args[:3],
        a,
        b,
    ]:
        raise ValueError("schedule mismatch")
    gate.cold.verify(
        "read", {"begin": at, "end": at, "amount": BASE[0], "html": data["html"]}
    )


def validate_quote(data, period):
    if set(data) != {"version", "begin", "end", "status", "amount", "at"}:
        raise ValueError("quote keys")
    gate.verify("quote", data)
    v = period["version"] if period else 0
    at = data["at"]
    if at != data["begin"] or data["version"] != v:
        raise ValueError("time or revision mismatch")
    current = period and period["open"] <= at < period["close"]
    price, stock, fee = (
        (period[k] for k in ("price", "stock", "fee")) if current else BASE
    )
    if (data["amount"], data["status"]) != (
        (price + fee, 201) if stock else (None, 400)
    ):
        raise ValueError("cart contradicts effective rule")


class Merchant:
    def __init__(self, proc):
        self.proc = proc
        self.period = None
        self.lock = threading.Lock()

    def _send(self, op, args):
        from select import select

        self.proc.stdin.write(json.dumps([1, op, args]) + "\n")
        self.proc.stdin.flush()
        if not select([self.proc.stdout], [], [], 30)[0]:
            raise TimeoutError("scheduled cart")
        seq, r = json.loads(self.proc.stdout.readline())
        if seq != 1:
            raise ValueError("malformed response")
        return r

    def _schedule(self, op, price, stock, fee, a, b):
        args = [
            integer(price, 95000, 120000),
            integer(stock, 0, 1),
            integer(fee, 0, 25000),
            a,
            b,
        ]
        with self.lock:
            if op == "replace" and not self.period:
                raise ValueError("no schedule")
            result = self._send(op, args)
            validate_schedule(result, args, op == "arm")
            if result["version"] != (self.period["version"] + 1 if self.period else 1):
                raise ValueError("nonsequential version")
            self.period = result.copy()
            return result

    def arm(self, price, stock, fee, delay, duration):
        return self._schedule(
            "arm", price, stock, fee, integer(delay, 0, DAY), integer(duration, 1, DAY)
        )

    def replace(self, price, stock, fee, open, close):
        integer(open, 1, 10**14)
        integer(close, open + 1, min(open + DAY, 10**14))
        return self._schedule("replace", price, stock, fee, open, close)

    def quote(self):
        with self.lock:
            q = self._send("quote", None)
            validate_quote(q, self.period)
            return q


@contextmanager
def shop():
    from select import select

    old = "optional.catch_renew_crossing_woo_live"
    script = (ROOT / gate.SCRIPT).read_text()
    if script.count(old) != 1:
        raise ValueError("sandbox script drift")
    with subprocess.Popen(
        [
            "sh",
            "-c",
            script.replace(old, "optional.catch_renew_dropstart_woo_live"),
            gate.SCRIPT,
        ],
        cwd=ROOT,
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        bufsize=1,
    ) as proc:
        try:
            if (
                not select([proc.stdout], [], [], 120)[0]
                or proc.stdout.readline() != "ready\n"
            ):
                raise RuntimeError("schedule worker failed")
            yield Merchant(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=45)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc.returncode:
            raise RuntimeError("shop did not close cleanly")


if __name__ == "__main__":
    from . import catch_renew_dropstart_woo_check as check

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    print(
        json.dumps(
            check.audit(
                check.capture() if parser.parse_args().live else check.frozen()
            ),
            indent=2,
        )
    )

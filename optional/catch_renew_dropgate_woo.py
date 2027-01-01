"""Disposable DropGate store. Only OW-D can change, with no external traffic."""

import argparse
import json
import subprocess
from concurrent.futures import Future
from contextlib import contextmanager
from hashlib import sha256

from . import catch_renew_dropline_woo as cold
from .catch_renew_dropline_woo import ROOT, SCRIPT


def sources():
    files = (
        "optional/catch_renew_dropgate_woo.py",
        "optional/catch_renew_dropgate_woo_live.py",
        "optional/catch_renew_dropgate_woo_lab.php",
        "optional/catch_renew_dropgate_woo_cart.php",
    )
    return cold.sources() | {
        f: sha256((ROOT / f).read_bytes()).hexdigest() for f in files
    }


def integer(value, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError("unsupported integer")
    return value


def verify(op, r, arg=None):
    if op == "notice":
        if r is None:
            return None
        integer(r["pending"], 1, 10**14)
        integer(r["version"], 1, 10**8)
        return r
    if not isinstance(r, dict):
        raise TypeError("missing store evidence")
    integer(r["begin"], 1, 10**14)
    integer(r["end"], r["begin"], 10**14)
    if r["version"] is not None:
        integer(r["version"], 0, 10**8)
    if op == "quote":
        if r["status"] == 201:
            integer(r["amount"], 95000, 145000)
        elif r["status"] != 400 or r["amount"] is not None:
            raise ValueError("unexpected cart")
    else:
        integer(r["price"], 95000, 120000)
        integer(r["fee"], 0, 25000)
        integer(r["stock"], 0, 1)
        cold.verify(
            "read",
            {
                "begin": r["begin"],
                "end": r["end"],
                "html": r["html"],
                "amount": r["price"],
            },
        )
        if op == "save":
            if r["version"] is None or arg[:3] != [r["price"], r["stock"], r["fee"]]:
                raise ValueError("uncommitted change")
            if arg[3]:
                integer(r["pending"], 1, r["begin"] - arg[3] + 1)
            elif r["pending"] is not None:
                raise ValueError("unexpected advance notice")
    return r


class Merchant(cold.Merchant):
    def _call(self, op, price=None):
        with self.lock:
            if self.stopped:
                raise RuntimeError("Woo lab stopped")
            seq = next(self.ids)
            f = self.pending[seq] = Future()
            self.proc.stdin.write(json.dumps([seq, op, price]) + "\n")
            self.proc.stdin.flush()
        return verify(op, f.result(timeout=75), price)

    def edit(self, price, stock, fee, lead=0):
        args = [
            integer(price, 95000, 120000),
            integer(stock, 0, 1),
            integer(fee, 0, 25000),
            integer(lead, 0, 75),
        ]
        return self._call("save", args)

    def notice(self, timeout=5):
        if type(timeout) not in (float, int) or not 0 <= timeout <= 30:
            raise ValueError("timeout")
        return self._call("notice", timeout)

    def oracle(self):
        return self._call("quote", "oracle")


@contextmanager
def shop():
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_crossing_woo_live",
            "optional.catch_renew_dropgate_woo_live",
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


if __name__ == "__main__":
    from . import catch_renew_dropgate_woo_check as lab

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    print(json.dumps(lab.audit(lab.run() if args.live else lab.frozen()), indent=2))

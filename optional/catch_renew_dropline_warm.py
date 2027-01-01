"""DropLine with a dedicated guest worker. Writers and reference carts remain cold."""

import subprocess
from contextlib import contextmanager
from hashlib import sha256

from . import catch_renew_dropline_woo as cold
from .catch_renew_dropline_woo import ROOT, SCRIPT


def sources():
    files = (
        "optional/catch_renew_dropline_warm.py",
        "optional/catch_renew_dropline_warm_live.py",
        "optional/catch_renew_dropline_warm.php",
    )
    return cold.sources() | {
        f: sha256((ROOT / f).read_bytes()).hexdigest() for f in files
    }


class Merchant(cold.Merchant):
    def oracle(self):
        return self._call("quote", "oracle")


@contextmanager
def shop():
    script = (
        (ROOT / SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_crossing_woo_live",
            "optional.catch_renew_dropline_warm_live",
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

"""One isolated seller, one Node reader, one missed signal and a process restart."""

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = "OfferWatch-Sync.pyz"
PIN = "f55b06f64e4f5394e4a384d64f53edbf91522a7b55d8064f7f1ba763a437f607"
JS = "catch_signal_node.cjs"
SERIES = "Store"
AT = 1700000000


def sources():
    if __package__:
        from . import catch_signal_lab as lab
        from .catch_kit import sync_app

        app = sync_app()
    else:
        # The unpacked kit carries a frozen Python application, no optional package.
        app = (HERE / APP).read_bytes()
        if hashlib.sha256(app).hexdigest() != PIN:
            raise ValueError("hold")
        sys.path.insert(0, str(HERE / APP))
        spec = importlib.util.spec_from_file_location(
            "_local_signal_fixture", HERE / "catch_signal_lab.py"
        )
        lab = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(lab)
    from tools.offerwatch_catch_source_cli import sample

    lab.need(hashlib.sha256(app).hexdigest() == PIN)
    return app, lab, sample


@contextmanager
def launch(root, home, seconds):
    with subprocess.Popen(
        ["node", root / JS, home, str(seconds)],
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as child:
        guard = threading.Timer(seconds + 6, child.kill)
        guard.start()
        try:
            yield child
        finally:
            guard.cancel()
            if child.poll() is None:
                child.kill()


def demo(with_receipts=False):
    app, lab, sample = sources()
    need = lab.need
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / APP).write_bytes(app)
        (root / JS).write_bytes((HERE / JS).read_bytes())
        home = root / "agent"
        public = root / "public.jsonl"
        rows = []
        with lab.host(SERIES, public, None) as service:
            service.trust(home)

            def post(n, mode="normal"):
                fee = 4000 if n % 2 else 7000
                lab.wire.seller.publish(SERIES, public, sample(AT + n, fee))
                service.publish(n, mode)

            def receipt(child, n, reason):
                row = json.loads(child.stdout.readline())
                need(row["type"] == "receipt" and row["status"] == "synced")
                need((row["reason"], row["lines"], row["end"]) == (reason, n, AT + n))
                need(row["sha256"] == hashlib.sha256(public.read_bytes()).hexdigest())
                need(public.read_bytes() == (home / ".prices.jsonl").read_bytes())
                rows.append(row)

            def done(child, frames, receipts):
                remaining, stderr = child.communicate(timeout=7)
                need(child.returncode == 0 and not stderr)
                result = json.loads(remaining)
                need(result["type"] == "done" and result["status"] == "checked")
                need(result["frames"] == frames and result["receipts"] == receipts)
                need(not result["displayed"] and service.drain())

            post(1)
            with launch(root, home, 4) as first:
                receipt(first, 1, "start")
                end = time.monotonic() + 2
                while service.stats()["frames"] < 1:
                    need(time.monotonic() < end)
                    time.sleep(0.01)
                post(2, "double")
                receipt(first, 2, "change")
                post(3, "drop")
                receipt(first, 3, "repair")
                done(first, 3, 3)

            post(4)
            with launch(root, home, 1) as second:
                receipt(second, 4, "start")
                done(second, 1, 1)
            stats = service.stats()
            need(
                stats["check"] == stats["bad"] == stats["busy"] == stats["errors"] == 0
            )
            need(stats["events"] == 2 and stats["sync"] == 4 and stats["frames"] == 4)
            return {
                **({"receipts": rows} if with_receipts else {}),
                "status": "demo",
                "synthetic": True,
                "displayed": False,
                "lines": [row["lines"] for row in rows],
                "reasons": [row["reason"] for row in rows],
                "last_observed": rows[-1]["end"],
                "sync": stats["sync"],
                "streams": stats["events"],
                "hints": stats["frames"],
                "doubled": stats["doubled"],
                "dropped": stats["dropped"],
                "checkouts": stats["check"],
            }


if __name__ == "__main__":
    try:
        if sys.argv[1:] not in ([], ["--receipts"]):
            raise ValueError
        print(json.dumps(demo(bool(sys.argv[1:])), sort_keys=True))
    except PermissionError:
        print("hold permission", file=sys.stderr)
        raise SystemExit(2) from None
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError, KeyError):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None

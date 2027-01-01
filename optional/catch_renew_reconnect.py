"""Clock the public MCP read within the existing isolated cart and desktop trial."""

import json
import select
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_checkpoint as keeper

from . import catch_renew_delivery as run

ROOT = Path(__file__).resolve().parents[1]
PLAN = run.PLAN.with_name("catch-renew-reconnect-plan.ko.md")
CJS = Path(__file__).resolve().with_suffix(".cjs")
OUTPUT = run.OUTPUT.with_name("catch-renew-reconnect.json")
now, need = run.lab.now, run.need


def exact(a, b):
    need(a == b)


def sources():
    return [
        run.live.trial.digest(p)
        for p in (
            PLAN,
            CJS,
            __file__,
            keeper.__file__,
            keeper.public.__file__,
            keeper.protocol.__file__,
            keeper.protocol.board.__file__,
        )
    ]


def panel(readings, *, edit=False):
    lines = [run.delivery.calendar.HEADER]
    changed = 0
    for i, item in enumerate(readings):
        for product in run.w.read(item.raw):
            n, p = product["sku"], product["prices"]
            price = p["price"]
            if edit and i == 1 and n in ("WX-101", "WX-102"):
                price = str(run.r.prev.unit(n)) if price == "120000" else "120000"
                changed += 1
            lines.append(
                ",".join(
                    [
                        n,
                        str(item.requested_ms),
                        str(item.observed_ms),
                        p["regular_price"],
                        price,
                    ]
                )
            )
    exact(changed, 2 * int(edit))
    return ("\n".join(lines) + "\n").encode()


class Connection:
    def __init__(self, root, case):
        self.csv = root / "prices.csv"
        self.db = root / "published.sqlite"
        self.version = "2026-07-28" if case == "B" else "2025-11-25"
        self.log = []
        self.proc = None
        self.sample = []

    def replace(self, raw):
        tmp = self.csv.with_suffix(".next")
        tmp.write_bytes(raw)
        tmp.replace(self.csv)

    def close(self):
        if self.proc is not None:
            proc, self.proc = self.proc, None
            with proc:
                try:
                    extra, _ = proc.communicate("exit\n", timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
                exact((proc.returncode, extra), (0, ""))

    def fetch(self, phase, mode="new", *, close=False):
        begin = now()
        cold = self.proc is None
        if cold:
            self.proc = subprocess.Popen(
                [
                    "node",
                    str(CJS),
                    sys.executable,
                    self.version,
                    str(self.csv),
                    str(self.db),
                    mode,
                ],
                cwd=ROOT,
                text=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
        p = self.proc
        p.stdin.write("read\n")
        p.stdin.flush()
        need(select.select([p.stdout], [], [], 4)[0])
        result = json.loads(p.stdout.readline())
        received = now()
        if close:
            self.close()
        self.log.append(
            {
                "phase": phase,
                "mode": mode,
                "begin": begin,
                "cold": cold,
                "received": received,
                "done": now(),
                "read": result,
            }
        )
        return result["text"].encode()

    def collect(self, item):
        self.sample.append(item)
        if len(self.sample) == 2:
            self.replace(panel(self.sample))
            keeper.initialize(self.csv, self.db, "Store")
            exact(
                self.fetch("early", close=True),
                run.delivery.calendar.pack(self.csv.read_bytes()),
            )
        elif len(self.sample) == 3:
            self.replace(panel(self.sample, edit=True))
            begin = now()
            rejected = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-S",
                    "-m",
                    "tools.offerwatch_renew_checkpoint",
                    "mcp",
                    "Store",
                    str(self.csv),
                    str(self.db),
                ],
                input=b"",
                cwd=ROOT,
                capture_output=True,
                check=False,
                timeout=3,
            )
            exact(
                (rejected.returncode, rejected.stdout, rejected.stderr),
                (2, b"", b"hold\n"),
            )
            self.log.append(
                {
                    "phase": "hold",
                    "begin": begin,
                    "done": now(),
                    "status": rejected.returncode,
                    "error": rejected.stderr.decode(),
                    "stdout": len(rejected.stdout),
                }
            )
            exact(
                self.fetch("changed", "old", close=True),
                run.delivery.calendar.pack(self.csv.read_bytes()),
            )
            self.replace(panel(self.sample))
        return item

    def read(self, readings):
        i = len(self.sample) - 4
        exact(readings, self.sample[:3] + self.sample[-1:])
        self.replace(panel(self.sample))
        data = self.fetch(("first", "last", "reopen")[i], close=i == 2)
        exact(data, run.delivery.calendar.pack(panel(readings)))
        return data


def take(binary, case):
    observe = run.observe
    with ExitStack() as stack:
        connection = Connection(
            Path(stack.enter_context(tempfile.TemporaryDirectory())), case
        )
        stack.callback(connection.close)
        stack.enter_context(
            patch.object(run, "observe", lambda *a: connection.collect(observe(*a)))
        )
        stack.enter_context(patch.object(run, "packet", connection.read))
        doc = run.take(binary, case)
    return doc | {"connection": connection.log, "transport": sources()}


def main(args):
    if args:
        need(len(args) == 2 and args[0] == "--measure" and not OUTPUT.exists())
        for case in run.CASES:
            target = ROOT / "artifacts" / ("renew-reconnect-" + case + ".json")
            need(not target.exists())
            doc = take(args[1], case)
            with target.open("xb") as f:
                f.write(run.w.encode(doc).encode())
            print(
                case,
                doc["completed"],
                doc["restart"],
                doc["armed_ms"] - doc["t"],
                flush=True,
            )
        return
    from .catch_renew_reconnect_review import verify

    print(verify(json.loads(OUTPUT.read_bytes())))


if __name__ == "__main__":
    main(sys.argv[1:])

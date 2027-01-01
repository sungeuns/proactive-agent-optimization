"""Local MCP read and a one-shot readiness signal with a periodic fallback."""

import os
import select
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from . import offerwatch_renew_lotkeep_mcp as prior
from . import offerwatch_renew_lotwake as wake

keep = wake.keep
check = keep.check
ERRORS = (*prior.ERRORS, subprocess.SubprocessError)
parse = keep.sync.lot.base.parse
client = prior.client


class Session(prior.Session):
    def read(self):
        try:
            packet = wake.latest(self.path)
            wake.validate(packet, self.market)
            check(wake.consistent(self.current, packet))
            if not self.valid or packet["recent"] != self.current["recent"]:
                self.at += 1
            self.current = packet
            self.valid = True
            self.stamp = None
            return keep.encode(packet).decode("ascii")
        except ERRORS as exc:
            self.invalidate()
            raise ValueError("No committed offer") from exc


class Reader(client.Client):
    def read(self, scope):
        (row,) = self.call("resources/read", client.PARAM)["contents"]
        check(row["uri"] == prior.URI and row["mimeType"] == "application/json")
        packet = parse(row["text"].encode("ascii"))
        wake.validate(packet, scope)
        self.count += 1
        return packet


@contextmanager
def server(app, db, scope):
    args = [
        sys.executable,
        "-I",
        "-B",
        "-S",
        str(app),
        "serve",
        str(Path(db).absolute()),
        scope["shop"],
        *scope["skus"],
        scope["series"],
    ]
    with subprocess.Popen(
        args, stdout=subprocess.PIPE, stdin=subprocess.PIPE, env={}
    ) as child:
        try:
            agent = Reader(child)
            agent.connect()
            yield agent
        finally:
            try:
                child.stdin.close()
                check(child.wait(timeout=5) == 0)
            except BaseException:
                if child.poll() is None:
                    child.kill()
                    child.wait()
                raise


def wait_until(due_us, fd=None):
    """Accept one ASCII R from a trusted local service-ready descriptor, no offer data."""
    keep.number(due_us, 0, keep.sync.LIMIT)
    while (remaining := due_us - time.monotonic_ns() // 1000) > 0:
        delay = min(remaining / 1e6, 60)
        if fd is None:
            time.sleep(delay)
        elif select.select([fd], [], [], delay)[0]:
            if os.read(fd, 1) == b"R" and time.monotonic_ns() // 1000 < due_us:
                return "ready"
            fd = None
    return "timer"


def read_once(app, seller, reader, scope, due_us, fd=None, *, at=None):
    reason = wait_until(due_us, fd)
    with server(app, seller, scope) as conn:
        packet = conn.read(scope)
    stamp = time.time_ns() // 1000000 if at is None else at
    result = wake.apply(
        reader, "reader", {"now": stamp, "packet": packet, "cancel": []}
    )
    return {"reason": reason, "traffic": conn.traffic, "result": result}


def main():
    try:
        op, *args = sys.argv[1:]
        if op == "serve":
            db, shop, a, b, series = args
            prior.prior.origin.serve(
                Session(db, shop, [a, b], series), sys.stdin.buffer, sys.stdout.buffer
            )
            return 0
        if op in ("wait", "watch"):
            if op == "watch":
                *args, expiry = args
                check(expiry.isascii() and expiry.isdecimal() and len(expiry) <= 16)
                end = keep.number(int(expiry), 0, keep.sync.LIMIT)
            seller, reader, shop, a, b, series, ms = args
            check(ms.isascii() and ms.isdecimal() and len(ms) <= 8)
            due = time.monotonic_ns() // 1000 + keep.number(int(ms), 0, 86400000) * 1000
            out = read_once(
                Path(sys.argv[0]).absolute(),
                seller,
                reader,
                keep.identity(shop, [a, b], series),
                due,
                sys.stdin.fileno(),
            )
            if op == "watch":
                mono = time.monotonic_ns() // 1000
                now = time.time_ns() // 1000000
                inbox = out["result"]["inbox"]
                until = min([end] + [v["until"] for v in inbox.values()])
                gate = wake.due(now, until)
                visible = inbox if gate["show"] else {}
                print(
                    keep.encode(
                        {
                            "reason": out["reason"],
                            "visible": visible,
                            "close": gate["close"],
                        }
                    ).decode(),
                    flush=True,
                )
                if visible:
                    stop = mono + (gate["close"] - now) * 1000
                    wait_until(stop)
                    print(
                        keep.encode(
                            {"visible": {}, "closed": time.time_ns() // 1000000}
                        ).decode(),
                        flush=True,
                    )
                return 0
        elif op in ("seller", "reader"):
            (db,) = args
            out = wake.apply(
                db, op, parse(sys.stdin.buffer.read(keep.sync.lot.base.LIMIT + 1))
            )
        elif op == "latest":
            (db,) = args
            out = wake.latest(db)
        else:
            check(op in ("new-seller", "new-reader"))
            (out,) = keep.main([op, *args])
        print(keep.encode(out).decode("ascii"), flush=True)
        return 0
    except ERRORS:
        print("hold", file=sys.stderr)
        return 2

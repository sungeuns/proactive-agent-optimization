"""Read the latest committed public snapshot only, over a local MCP pipe."""

import sqlite3
import subprocess
import sys
from contextlib import contextmanager

from . import offerwatch_renew_lotkeep as keep
from . import offerwatch_renew_lotsync_client as client
from . import offerwatch_renew_lotsync_mcp as prior

check = keep.check
URI = prior.URI
ERRORS = (*prior.ERRORS, sqlite3.Error, KeyError)


class Session(prior.Session):
    def __init__(self, db, shop, skus, series):
        self.market = keep.identity(shop, skus, series)
        super().__init__(db, shop, skus)

    def read(self):
        try:
            message = keep.latest(self.path)
            keep.validate(message, self.market)
            old = self.current
            if old:
                check(keep.follows(old, message))
                check(message["current"]["observed"] >= old["current"]["observed"])
            # The observed stamp belongs to this read. Check again on listener ticks.
            if not self.valid or message["current"]["seq"] != old["current"]["seq"]:
                self.at += 1
            self.current = message
            self.valid = True
            self.stamp = None
            return keep.encode(message).decode("ascii")
        except ERRORS as exc:
            self.invalidate()
            raise ValueError("No committed offer") from exc


class Reader(client.Client):
    def read(self, scope):
        (row,) = self.call("resources/read", client.PARAM)["contents"]
        check(row["uri"] == URI and row["mimeType"] == "application/json")
        packet = keep.sync.lot.base.parse(row["text"].encode("ascii"))
        keep.validate(packet, scope)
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
        str(db),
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


def main():
    if sys.argv[1:2] != ["serve"]:
        return keep.run()
    try:
        _, _, db, shop, q, s, series = sys.argv
        prior.origin.serve(
            Session(db, shop, [q, s], series), sys.stdin.buffer, sys.stdout.buffer
        )
        return 0
    except ERRORS:
        print("hold", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Serve a single operator-selected public Runner CSV over local MCP stdio."""

import os
import stat
import sys
from pathlib import Path

from tools import offerwatch_catch_origin_mcp as origin
from tools import offerwatch_renew_sentry as sentry

URI = "offerwatch://local/delivered-price"
RESOURCE = {
    "uri": URI,
    "name": "Public one-unit delivered price observation (KRW)",
    "mimeType": "application/json",
}
SERVER = {"name": "offerwatch-delivered-price", "version": "0.1.0"}
w = sentry.w
check = origin.board.check


def load(path):
    """Require a stable regular CSV in an operator-controlled local directory."""
    check(path.resolve(strict=True) == path)
    info = path.lstat()
    check(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and 0 < info.st_size <= w.p.LIMIT
    )
    stamp = origin.signature(info)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        check(origin.signature(os.fstat(fd)) == stamp)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            check(stream.readline(256).rstrip(b"\r\n") == w.postage.HEADER.encode())
            stream.seek(0)
            raw = stream.read(info.st_size + 1)
        check(len(raw) == info.st_size)
        check(origin.signature(os.fstat(fd)) == origin.signature(path.lstat()) == stamp)
    finally:
        os.close(fd)
    scope, rows = w.parse(raw.decode("ascii"))
    return scope, rows, stamp


def route(request):
    """Never expose the inherited board URI or accept an alternate source."""
    if type(request) is not dict or type(request.get("params")) is not dict:
        return request
    args = request["params"]
    method = request.get("method")
    if method == "subscriptions/listen":
        valid = args.get("notifications") == {"resourceSubscriptions": [URI]}
        target = {"resourceSubscriptions": [origin.URI]} if valid else {}
        return {**request, "params": {**args, "notifications": target}}
    if (
        method in ("resources/read", "resources/subscribe", "resources/unsubscribe")
        and "uri" in args
    ):
        target = origin.URI if args["uri"] == URI else ""
        return {**request, "params": {**args, "uri": target}}
    return request


class Session(origin.Session):
    def __init__(self, path):
        path = Path(path)
        check(path.is_absolute() and ".." not in path.parts)
        self.at = 0  # Local transition sequence, independent of seller revision.
        self.valid = False
        self.current = None
        super().__init__(path)

    def invalidate(self):
        if self.valid:
            self.at += 1
            self.valid = False

    def read(self):
        try:
            scope, rows, stamp = load(self.path)
            if self.current is not None:
                check(scope == self.scope)
                # The preceding latest row is a watermark, not an append requirement.
                w.merge([self.current], rows, self.current[0])
            packet = sentry.public(scope, rows[-1])
            text = origin.board.encode(packet).decode("ascii")
        except origin.ERRORS:
            self.invalidate()
            raise
        if not self.valid or self.current != rows[-1]:
            self.at += 1
        self.scope, self.current = scope, rows[-1]
        self.valid, self.stamp = True, stamp
        return text

    def updates(self):
        if not self.listeners:
            return []
        try:
            if not self.valid or origin.signature(self.path.lstat()) != self.stamp:
                self.read()
        except origin.ERRORS:
            self.invalidate()
        # Notify on observed failure and again on recovery, including the same row.
        # A concurrent resources/read cannot consume an existing listener's signal.
        result = []
        for key, seen in self.listeners.items():
            if seen < self.at:
                self.listeners[key] = self.at
                result.append(
                    origin.notice("notifications/resources/updated", key, uri=URI)
                )
        return result

    def handle(self, request):
        reply = super().handle(route(request))
        if reply is None or "error" in reply:
            return reply
        if "method" in reply:
            reply["params"]["notifications"] = {"resourceSubscriptions": [URI]}
            return reply
        result = reply["result"]
        if "serverInfo" in result:
            result["serverInfo"] = SERVER.copy()
        if "_meta" in result:
            result["_meta"][origin.PREFIX + "serverInfo"] = SERVER.copy()
        if "resources" in result:
            result["resources"] = [RESOURCE.copy()]
        if "contents" in result:
            result["contents"][0]["uri"] = URI
        return reply


def main(args=None):
    args = sys.argv[1:] if args is None else args
    try:
        check(
            len(args) == 1 and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK")
        )
        origin.serve(Session(args[0]), sys.stdin.buffer, sys.stdout.buffer)
    except origin.ERRORS:
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

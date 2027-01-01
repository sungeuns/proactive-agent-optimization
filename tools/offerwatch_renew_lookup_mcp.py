"""Local pilot. Publish an operator-selected, append-only public price panel over stdio."""

import os
import stat
import sys

from tools import offerwatch_catch_origin_mcp as protocol
from tools import offerwatch_renew_calendar as calendar

URI = "offerwatch://local/regular-prices"
RESOURCE = {
    "uri": URI,
    "name": "Public prices with last regular observation",
    "mimeType": "application/json",
}
SERVER = {"name": "offerwatch-price-history", "version": "0.1.0"}
check = calendar.check


def load(path):
    """Read an entire stable panel. The operator controls the path and its directory."""
    check(path.resolve(strict=True) == path)
    first = path.lstat()
    check(
        stat.S_ISREG(first.st_mode)
        and first.st_nlink == 1
        and 0 < first.st_size <= calendar.LIMIT
    )
    sig = protocol.signature(first)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        check(protocol.signature(os.fstat(fd)) == sig)
        data = f.read(first.st_size + 1)
        check(len(data) == first.st_size and data.endswith(b"\n"))
        check(
            protocol.signature(os.fstat(fd)) == protocol.signature(path.lstat()) == sig
        )
    return data, sig


def route(request):
    """Keep the existing server's board and this resource in separate namespaces."""
    if type(request) is not dict or type(request.get("params")) is not dict:
        return request
    args = request["params"]
    method = request.get("method")
    if (
        method in ("resources/read", "resources/subscribe", "resources/unsubscribe")
        and "uri" in args
    ):
        key = args["uri"]
        return {
            **request,
            "params": {**args, "uri": protocol.URI if key == URI else ""},
        }
    if method == "subscriptions/listen":
        valid = args.get("notifications") == {"resourceSubscriptions": [URI]}
        return {
            **request,
            "params": {
                **args,
                "notifications": {"resourceSubscriptions": [protocol.URI]}
                if valid
                else {},
            },
        }
    return request


class Session(protocol.Session):
    def read(self):
        raw, stamp = load(self.path)
        if self.scope is not None:
            check(raw.startswith(self.scope))
        payload = calendar.pack(raw)
        data = protocol.board.read(payload)
        check(len(data) == 3)
        self.at = data[1]
        self.scope = raw
        self.text = payload.decode("ascii")
        self.stamp = stamp
        self.rejected = None
        return self.text

    def updates(self):
        events = super().updates()
        for item in events:
            item["params"]["uri"] = URI
        return events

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
            result["_meta"][protocol.PREFIX + "serverInfo"] = SERVER.copy()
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
        protocol.serve(Session(args[0]), sys.stdin.buffer, sys.stdout.buffer)
    except protocol.ERRORS:
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

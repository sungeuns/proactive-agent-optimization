"""Optional private agent integration. The MCP process never contacts the store."""

import argparse
import json
import os
import secrets
import sqlite3
import stat
import sys
import tempfile
import time
from pathlib import Path

from . import offerwatch_catch_origin_mcp as mcp
from . import offerwatch_renew_bulletin as api
from . import offerwatch_renew_bulletin_cli as cli
from .offerwatch_renew_watchlist import desktop, integer, require, unique
from .offerwatch_renew_watchlist_agent import state

FILE = "notice.json"
IDLE = {"state": "quiet"}
ACTIVE = ("candidate", "submitted", "unconfirmed")
TTL = 15000


def private(folder, create=False):
    folder = Path(folder).absolute()
    require(folder.resolve() == folder)
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and stat.S_IMODE(info.st_mode) == 0o700
    )
    return folder


def pulse(folder, event, now=time.time):
    """Publish only the last decision type and a short exclusive deadline."""
    if event.get("status") not in ACTIVE:
        return
    t = int(now() * 1000)
    end = min(t + TTL, int(event["until"] * 1000))
    if end <= t:
        return
    item = {"state": event["status"], "atMs": t, "untilMs": end}
    directory = private(folder)
    with tempfile.NamedTemporaryFile(dir=directory, mode="w", delete=False) as f:
        json.dump(item, f, separators=(",", ":"))
    Path(f.name).replace(directory / FILE)


def hint(folder, now=time.time):
    try:
        p = private(folder) / FILE
        info = p.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o600
        )
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            v = json.loads(f.read(257).decode("utf8"), object_pairs_hook=unique)
            require(not f.read(1))
        require(
            type(v) is dict
            and set(v) == {"state", "atMs", "untilMs"}
            and v["state"] in ACTIVE
        )
        t = integer(v["atMs"], 1, 10**13)
        end = integer(v["untilMs"], t + 1, t + TTL)
        require(t <= int(now() * 1000) < end)
        return v
    except (OSError, ValueError, RecursionError):
        return IDLE


class Session(mcp.Session):
    def read(self):
        text = json.dumps(hint(self.path), separators=(",", ":"))
        self.at = text
        return text

    def updates(self):
        if not self.listeners:
            return []
        self.read()
        result = []
        for key, previous in self.listeners.items():
            if self.at != previous:
                self.listeners[key] = self.at
                result.append(
                    mcp.notice("notifications/resources/updated", key, uri=mcp.URI)
                )
        return result


def config(folder):
    path = Path(sys.argv[0]).absolute()
    require(path.suffix == ".zip" and path.is_file())
    return {
        "mcpServers": {
            "offerwatch-bulletin": {
                "command": sys.executable,
                "args": [
                    "-I",
                    "-B",
                    "-S",
                    str(path),
                    "serve",
                    str(private(folder, True)),
                ],
            }
        }
    }


def host(argv):
    parser = argparse.ArgumentParser(
        description="OfferWatch Bulletin · local agent signals"
    )
    sub = parser.add_subparsers(dest="action", required=True)
    for key in ("config", "serve", "signal-demo", "relay"):
        p = sub.add_parser(key)
        p.add_argument(
            "folder", help="owner-only directory for the latest anonymous event"
        )
        if key == "relay":
            p.add_argument("origin")
            p.add_argument("--state", default=".offerwatch-bulletin")
            p.add_argument("--seconds", type=int, default=300, metavar="30..3600")
            p.add_argument("--notify", action="store_true")
            p.add_argument(
                "--spread",
                type=int,
                default=0,
                metavar="0..29",
                help="random offset in whole seconds for advertised starts",
            )
    a = parser.parse_args(argv)
    directory = private(a.folder, a.action != "serve")
    if a.action == "config":
        cli.emit(config(directory))
    elif a.action == "serve":
        mcp.serve(Session(directory), sys.stdin.buffer, sys.stdout.buffer)
    elif a.action == "signal-demo":
        pulse(directory, {"status": "candidate", "until": time.time() + 2})
    else:
        integer(a.seconds, 30, 3600)
        phase = secrets.randbelow(integer(a.spread, 0, 29) + 1)

        def send(event):
            pulse(directory, event)
            cli.emit(event)

        with state(a.state, a.origin) as db:
            api.run(
                db,
                lambda path: spread(api.transport(a.origin, path), phase),
                send,
                a.seconds,
                desktop if a.notify else None,
            )


def spread(page, offset):
    integer(offset, 0, 29)
    if not page.next:
        return page
    return page._replace(next=page.next + offset)


def main():
    if sys.argv[1:2] and sys.argv[1] in ("config", "serve", "relay", "signal-demo"):
        try:
            host(sys.argv[1:])
        except (ValueError, OSError, sqlite3.Error):
            print("Check private folders and local approval.", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            return 130
        return 0
    return cli.main()


if __name__ == "__main__":
    sys.exit(main())

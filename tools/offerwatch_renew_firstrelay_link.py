"""Public JSON, gzip files, and paged local MCP delivery from one publisher."""

import argparse
import base64
import json
import re
import sqlite3
import sys
import time
import zlib
from pathlib import Path

from . import offerwatch_renew_firstrelay_cli as cli
from . import offerwatch_renew_firstrelay_pack as codec

market, relay, watch = cli.market, cli.relay, cli.watch
origin, need = market.origin, relay.need
CURSOR = origin.URI + "?packed="


class Session(market.Session):
    def handle(self, request):
        seq = None
        if type(request) is dict and request.get("method") == "resources/read":
            params = request.get("params")
            uri = params.get("uri") if type(params) is dict else None
            if (
                type(uri) is str
                and uri.startswith(CURSOR)
                and re.fullmatch(r"0|[1-9][0-9]{0,2}", uri[len(CURSOR) :])
            ):
                seq = int(uri[len(CURSOR) :])
                request = request | {"params": params | {"uri": origin.URI}}
        response = super().handle(request)
        if not response or "result" not in response:
            return response
        result = response["result"]
        if seq is not None and "contents" in result:
            if seq > self.at:
                return origin.error(request["id"], -32602, "Invalid cursor")
            raw = codec.write(self.previous, seq)
            result["contents"] = [
                {
                    "uri": uri,
                    "mimeType": "application/gzip",
                    "blob": base64.b64encode(raw).decode("ascii"),
                }
            ]
        if "resourceTemplates" in result:
            result["resourceTemplates"].append(
                {
                    "uriTemplate": CURSOR + "{after}",
                    "name": "Compressed public changes after edition",
                    "mimeType": "application/gzip",
                }
            )
        return response


def follow(path, board, rounds, interval, pause=time.sleep):
    """Read a local merchant feed until review, expiry, cancellation or a bounded stop."""
    relay.number(rounds, 100001)
    relay.number(interval, 86401)
    last = None
    for tick in range(rounds):
        if tick:
            pause(interval)
        state = watch.load(path)
        status = watch.status(state, watch.now())
        if status["action"] != "observing":
            yield status
            return
        try:
            doc, _ = market.read(board)
            need(type(doc) is dict and doc.get("from") == 0)
            relay.validate(doc)
            if doc != state["board"]:
                status = watch.receive(path, doc, watch.now)
            else:
                latest = watch.load(path)
                need(latest == state)
                status = watch.status(latest, watch.now())
        except (OSError, IndexError, TypeError, KeyError, RecursionError, ValueError):
            status = {"action": "hold", "error": "waiting for a consistent public file"}
        if last != status:
            yield status
            last = status
        if (
            status.get("pending")
            or status.get("candidates")
            or status["action"] not in ("observing", "hold")
        ):
            return


def main():
    if sys.argv[1:2] in (["-h"], ["--help"]):
        print(
            "Optional commands: pack, sync, follow and mcp. Run COMMAND --help for options."
        )
    if len(sys.argv) < 2 or sys.argv[1] not in ("pack", "sync", "mcp", "follow"):
        return cli.main()
    p = argparse.ArgumentParser(description=__doc__)
    cmd = p.add_subparsers(dest="op", required=True)
    for name in ("pack", "sync", "mcp", "follow"):
        sub = cmd.add_parser(name)
        if name == "sync":
            sub.add_argument("--db", required=True, type=Path)
            sub.add_argument(
                "--file", type=Path, help="Read gzip bytes from this file or stdin"
            )
        else:
            sub.add_argument("--board", required=True, type=Path)
        if name == "follow":
            sub.add_argument("--db", type=Path, required=True)
            sub.add_argument("--interval", type=int, default=5)
            sub.add_argument("--rounds", type=int, default=60)
        if name == "pack":
            sub.add_argument("--after", type=int, default=0)
    args = p.parse_args()
    try:
        if args.op == "follow":
            for event in follow(args.db, args.board, args.rounds, args.interval):
                print(json.dumps(event), flush=True)
        elif args.op == "mcp":
            need(args.board.is_absolute())
            origin.serve(Session(args.board), sys.stdin.buffer, sys.stdout.buffer)
        elif args.op == "pack":
            doc, _ = market.read(args.board)
            sys.stdout.buffer.write(codec.write(doc, args.after))
        else:
            state = watch.load(args.db)
            if not state["active"]:
                print('{"action":"cancelled"}')
            else:
                if args.file:
                    need(args.file.is_file() and not args.file.is_symlink())
                    with args.file.open("rb") as stream:
                        raw = stream.read(relay.MAX + 1)
                else:
                    raw = sys.stdin.buffer.read(relay.MAX + 1)
                board = codec.read(raw, state["board"])
                print(json.dumps(watch.receive(args.db, board)))
    except (
        OSError,
        ValueError,
        EOFError,
        TypeError,
        IndexError,
        KeyError,
        sqlite3.Error,
        OverflowError,
        RecursionError,
        zlib.error,
    ):
        print(
            '{"action":"hold","error":"check public history and local watch"}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

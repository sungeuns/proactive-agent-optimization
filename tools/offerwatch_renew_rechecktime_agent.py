"""Read-only local recheck queue. A due review is not a price or availability claim."""

import argparse
import json
import os
import re
import runpy
import stat
import sys
import time
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_rechecktime as review
else:
    review = SimpleNamespace(
        **runpy.run_path(str(Path(__file__).with_name("review.py")))
    )

URI = "offerwatch://local/recheck"
MAX_MS = 253402300799999
FORMAT = "OfferWatch-Recheck-1"
LABEL = re.compile("[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
need = review.need


def clock():
    return time.time_ns() // 1000000


def unique(pairs):
    result = dict(pairs)
    need(len(result) == len(pairs))
    return result


def due(doc, now):
    """Evaluate a complete local snapshot. Missing or stale consent never grants work."""
    review.integer(now, 1, MAX_MS)
    need(
        type(doc) is dict
        and set(doc) == {"format", "watches"}
        and doc["format"] == FORMAT
    )
    rows = doc["watches"]
    need(type(rows) is list and len(rows) <= 128)
    seen = set()
    keys = []
    for row in rows:
        need(
            type(row) is dict
            and set(row) == {"sku", "state", "receivedAt", "until", "cost", "hint"}
        )
        sku = row["sku"]
        need(type(sku) is str and LABEL.fullmatch(sku) and sku.lower() not in seen)
        seen.add(sku.lower())
        need(row["state"] in ("active", "revoked", "checked"))
        start = review.integer(row["receivedAt"], 1, now)
        end = review.integer(row["until"], start + 1, MAX_MS)
        cost = review.integer(row["cost"], 0, 60000)
        target = review.accept_hint(row["hint"], now=start, until=end, cost=cost)
        if (
            row["state"] == "active"
            and target is not None
            and target <= now
            and now + cost < end
        ):
            keys.append(sku)
    return [{"sku": sku} for sku in sorted(keys)]


def snapshot(path):
    """Read one small regular file, including a check for concurrent replacement."""
    path = Path(path)
    info = path.lstat()
    need(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_size <= review.LIMIT
    )
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        actual = os.fstat(stream.fileno())
        need(os.path.samestat(info, actual) and stat.S_ISREG(actual.st_mode))
        data = stream.read(review.LIMIT + 1)
        after = path.lstat()
        need(
            os.path.samestat(actual, after)
            and after.st_nlink == 1
            and len(data) == info.st_size == after.st_size
            and info.st_mtime_ns == after.st_mtime_ns
        )
        return data


def read_resource(path):
    try:
        raw = snapshot(path)
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
        start = clock()
        items = due(doc, start)
        need(raw == snapshot(path))
        end = clock()
        need(end >= start and items == due(doc, end))
        return {"state": "ready", "items": items}
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        return {"state": "hold", "items": []}


def example(now):
    return {
        "format": FORMAT,
        "watches": [
            {
                "sku": "OW-" + key,
                "state": state,
                "receivedAt": now,
                "until": now + 600000,
                "cost": 600,
                "hint": {"reviewAt": now + delay if delay is not None else None},
            }
            for key, state, delay in (
                ("A", "active", 0),
                ("B", "active", 60000),
                ("C", "active", None),
                ("D", "revoked", 0),
                ("E", "checked", 0),
            )
        ],
    }


def rpc(path, msg):
    need(type(msg) is dict and msg.get("jsonrpc") == "2.0")
    method = msg.get("method")
    need(type(method) is str)
    if "id" not in msg:
        return None
    need(type(msg["id"]) in (str, int))
    base = {"jsonrpc": "2.0", "id": msg["id"]}
    if method == "initialize":
        params = msg.get("params", {})
        need(type(params) is dict)
        version = params.get("protocolVersion")
        if version not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
            version = "2025-11-25"
        result = {
            "protocolVersion": version,
            "capabilities": {"resources": {}},
            "serverInfo": {"name": "offerwatch-recheck", "version": "0.1.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "resources/list":
        result = {
            "resources": [
                {
                    "uri": URI,
                    "name": "Due inventory rechecks",
                    "mimeType": "application/json",
                }
            ]
        }
    elif method == "resources/templates/list":
        result = {"resourceTemplates": []}
    elif (
        method == "resources/read"
        and type(msg.get("params")) is dict
        and msg["params"].get("uri") == URI
        and set(msg["params"]) <= {"uri", "_meta"}
    ):
        result = {
            "contents": [
                {
                    "uri": URI,
                    "mimeType": "application/json",
                    "text": json.dumps(read_resource(path)),
                }
            ]
        }
    else:
        return {**base, "error": {"code": -32601, "message": "Unavailable"}}
    return {**base, "result": result}


def serve(path):
    stream = sys.stdin.buffer
    while raw := stream.readline(65537):
        if len(raw) > 65536:
            return
        try:
            response = rpc(path, json.loads(raw, object_pairs_hook=unique))
        except (ValueError, TypeError, OSError, RecursionError):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32603, "message": "Cannot read"},
            }
        if response:
            print(json.dumps(response), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="op", required=True)
    commands.add_parser("example")
    for name in ("check", "serve"):
        commands.add_parser(name).add_argument("path", type=Path)
    args = parser.parse_args()
    if args.op == "serve":
        serve(args.path)
    elif args.op == "example":
        print(json.dumps(example(clock()), indent=2))
    else:
        print(json.dumps(read_resource(args.path)))


if __name__ == "__main__":
    main()

"""Read-only stdio MCP resource. A local CLI separately records accepted revisions."""

import argparse
import json
import os
import runpy
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_resume_device as device
else:
    device = SimpleNamespace(
        **runpy.run_path(str(Path(__file__).with_name("device.py")))
    )

need = device.need
feed = device.feed
u = device.u
URI = "offerwatch://local/resume"


def read_resource(db, packet, head):
    """Fail closed on a revision mismatch, a partial file or an expired marker."""
    try:
        db = db.absolute()
        need(db.is_file() and not db.is_symlink())
        info = db.stat()
        need(info.st_nlink == 1)
        if os.name == "posix":
            need(info.st_uid == os.getuid() and not info.st_mode & 0o077)
        with closing(
            sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.25)
        ) as c:
            c.execute("PRAGMA trusted_schema=OFF")
            c.execute("PRAGMA query_only=ON")
            c.execute("BEGIN")
            row = c.execute("SELECT body FROM local_watch WHERE id=1").fetchone()
            need(row)
            state = json.loads(row[0], object_pairs_hook=u.unique)
            raw = feed.read(packet)
            stamp = u.read(head)
            seen = device.clock()
            data = feed.fresh(raw, stamp, seen)
            rev = data["revision"]
            need(state["scope"] == [data[k] for k in ("shop", "zone", "first")])
            need(
                state["current"] == rev and state["digest"] == u.unpack(stamp)["digest"]
            )
            u.integer(state["clock"], 1, seen)
            watches = state["watches"]
            need(type(watches) is dict and len(watches) <= 128)
            items = []
            for k, w in sorted(watches.items()):
                need(w["sku"] == k)
                if rev == w["joined"]:
                    continue
                if feed.witness(data, k, w["joined"], w["cap"], w["mode"]) is not None:
                    items.append(
                        {
                            "sku": k,
                            "total": feed.total(data["items"][k]),
                            "revision": rev,
                        }
                    )
            need(raw == feed.read(packet) and stamp == u.read(head))
            need(seen <= device.clock() < data["until"])
            return {"state": "ready", "items": items}
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
    ):
        return {"state": "hold", "items": []}


def rpc(paths, msg):
    need(type(msg) is dict and msg.get("jsonrpc") == "2.0")
    method = msg.get("method")
    if "id" not in msg:
        return None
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
            "serverInfo": {"name": "offerwatch-resume", "version": "0.1.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "resources/list":
        result = {
            "resources": [
                {
                    "uri": URI,
                    "name": "Discount candidates",
                    "mimeType": "application/json",
                }
            ]
        }
    elif method == "resources/templates/list":
        result = {"resourceTemplates": []}
    elif (
        method == "resources/read"
        and isinstance(msg.get("params"), dict)
        and msg["params"].get("uri") == URI
    ):
        result = {
            "contents": [
                {
                    "uri": URI,
                    "mimeType": "application/json",
                    "text": json.dumps(read_resource(*paths)),
                }
            ]
        }
    else:
        return {**base, "error": {"code": -32601, "message": "Unavailable"}}
    return {**base, "result": result}


def serve(paths):
    stream = sys.stdin.buffer
    while raw := stream.readline(65537):
        if len(raw) > 65536:
            return
        try:
            response = rpc(paths, json.loads(raw, object_pairs_hook=u.unique))
        except (ValueError, TypeError, OSError, RecursionError, sqlite3.Error):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32603, "message": "Cannot read"},
            }
        if response:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("db", "packet", "head"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    serve((args.db, args.packet, args.head))

"""Read a private list of live previously approved offers. Never send notifications."""

import argparse
import json
import os
import runpy
import sqlite3
import stat
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_onecheck as share
else:
    share = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("share.py"))))

agent = share.agent
need = agent.need
URI = "offerwatch://local/inbox"


def check_db(db):
    info = db.lstat()
    parent = db.parent.stat()
    need(db.resolve() == db and info.st_nlink == 1 and stat.S_ISREG(info.st_mode))
    need(
        info.st_uid == parent.st_uid == os.geteuid()
        and (info.st_mode | parent.st_mode) & 0o077 == 0
    )
    return info


def read(db, path):
    try:
        file = Path(db).absolute()
        source = check_db(file)
        raw = agent.snapshot(path)
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=agent.unique)
        now = agent.clock()
        eligible = agent.due(doc, now)
        items = []
        with closing(
            sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=0.25)
        ) as con:
            con.execute("PRAGMA trusted_schema=OFF")
            con.execute("PRAGMA query_only=ON")
            con.execute("BEGIN")
            need(con.execute("PRAGMA application_id").fetchone() == (share.IDENT,))
            need(
                con.execute("SELECT name,sql FROM sqlite_master").fetchall()
                == [("work", share.SCHEMA)]
            )
            for item in eligible:
                key = item["sku"]
                row = next(r for r in doc["watches"] if r["sku"] == key)
                ticket = (
                    key,
                    row["receivedAt"],
                    row["hint"]["reviewAt"],
                    row["until"],
                    row["cost"],
                )
                revision = json.dumps(ticket, separators=(",", ":"))
                matches = con.execute(
                    "SELECT event FROM work WHERE sku=? AND revision=? AND phase='accepted' LIMIT 2",
                    (key, revision),
                ).fetchall()
                need(len(matches) <= 1)
                if matches:
                    code = matches[0][0]
                    need(type(code) is str and agent.LABEL.fullmatch(code))
                    items.append({"sku": key, "event": code})
        need(raw == agent.snapshot(path) and os.path.samestat(source, check_db(file)))
        end = agent.clock()
        need(now <= end and eligible == agent.due(doc, end))
        return {"state": "ready", "items": items}
    except (
        ValueError,
        TypeError,
        RuntimeError,
        RecursionError,
        OverflowError,
        OSError,
        sqlite3.Error,
    ):
        return {"state": "hold", "items": []}


def rpc(db, path, msg):
    need(
        type(msg) is dict
        and msg.get("jsonrpc") == "2.0"
        and type(msg.get("method")) is str
    )
    if "id" not in msg:
        return None
    need(type(msg["id"]) in (str, int))
    base = {"jsonrpc": "2.0", "id": msg["id"]}
    method = msg["method"]
    if method in ("initialize", "ping", "resources/templates/list"):
        response = agent.rpc(path, msg)
        if method == "initialize":
            response["result"]["serverInfo"]["name"] = "offerwatch-inbox"
        return response
    if method == "resources/list":
        result = {
            "resources": [
                {
                    "name": "Local checks awaiting review",
                    "uri": URI,
                    "mimeType": "application/json",
                }
            ]
        }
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
                    "text": json.dumps(read(db, path)),
                }
            ]
        }
    else:
        return {**base, "error": {"code": -32601, "message": "Unavailable"}}
    return {**base, "result": result}


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("db", type=Path)
    ap.add_argument("file", type=Path)
    ap.add_argument("mode", choices=("check", "serve"))
    a = ap.parse_args()
    if a.mode == "check":
        print(json.dumps(read(a.db, a.file)))
        return
    while raw := sys.stdin.buffer.readline(65537):
        if len(raw) > 65536:
            return
        try:
            response = rpc(
                a.db, a.file, json.loads(raw, object_pairs_hook=agent.unique)
            )
        except (ValueError, TypeError, RecursionError):
            response = {
                "id": None,
                "jsonrpc": "2.0",
                "error": {"code": -32603, "message": "Cannot read"},
            }
        if response:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()

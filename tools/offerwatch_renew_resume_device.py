"""Offline consent ledger for one device, store and delivery zone. No message delivery."""

import argparse
import json
import os
import runpy
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_resume as feed
else:
    feed = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("resume.py"))))

need = feed.need
u = feed.u


def clock():
    return time.time_ns() // 1000000


def apply(
    db,
    op,
    *,
    packet=None,
    head=None,
    prefs=None,
    consent=False,
    sku=None,
    quote=None,
    now=None,
):
    """A check never consumes a watch. A verified receipt closes it exactly once."""
    path = Path(db).absolute()
    need(op in ("join", "revoke", "check", "accept"))
    if op != "revoke":
        data = feed.fresh(packet, head, now if now is not None else clock())
        scope = [data[k] for k in ("shop", "zone", "first")]
        rev = data["revision"]
        digest = u.unpack(head)["digest"]
    if op == "join":
        need(consent is True and type(prefs) is list and 1 <= len(prefs) <= 128)
        for item in prefs:
            need(type(item) is dict and set(item) == {"sku", "mode", "cap"})
            code = item["sku"]
            need(
                type(code) is str
                and code in data["items"]
                and feed.total(data["items"][code]) is not None
            )
            need(item["mode"] in feed.MODES)
            u.integer(item["cap"], 1)
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    need(path.is_file() and not path.is_symlink())
    info = path.stat()
    need(info.st_nlink == 1)
    if os.name == "posix":
        need(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as conn, conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("BEGIN IMMEDIATE")
        if op == "join":
            conn.execute(
                "CREATE TABLE IF NOT EXISTS local_watch (id INTEGER PRIMARY KEY,body TEXT NOT NULL)"
            )
        raw = conn.execute("SELECT body FROM local_watch WHERE id=1").fetchone()
        t = u.integer(now if now is not None else clock(), 1, u.LAST_MS)
        if raw is None:
            need(op == "join")
            state = {
                "scope": scope,
                "current": rev,
                "digest": digest,
                "clock": t,
                "watches": {},
            }
        else:
            state = json.loads(raw[0])
        active = state["watches"]
        if op == "revoke":
            need(type(sku) is str and u.LABEL.fullmatch(sku))
            answer = {"revoked": active.pop(sku, None) is not None}
        else:
            need(t >= state["clock"] and data["issued"] <= t < data["until"])
            need(
                scope == state["scope"]
                and (
                    rev > state["current"]
                    and data["issued"] > state["clock"]
                    or rev == state["current"]
                    and digest == state["digest"]
                )
            )
            state.update(current=rev, digest=digest)
            if op == "join":
                for item in prefs:
                    k = item["sku"]
                    need(k not in active)
                    active[k] = {**item, "joined": rev, "at": t}
                answer = {"count": len(active)}
            else:
                items = []
                for k, w in sorted(active.items()):
                    if rev <= w["joined"]:
                        continue
                    index = feed.witness(data, k, w["joined"], w["cap"], w["mode"])
                    if index is not None:
                        items.append(
                            {
                                "sku": k,
                                "total": feed.total(data["items"][k]),
                                "revision": rev,
                                "witness": index,
                            }
                        )
                if op == "check":
                    answer = {"items": items}
                else:
                    shop, zone, r, lines = u.catalog(quote)
                    need((shop, zone, r) == (*scope[:2], rev))
                    need(type(sku) is str and sku in lines)
                    matched = next(
                        (
                            item
                            for item in items
                            if item["sku"] == sku and lines[sku] == data["items"][sku]
                        ),
                        None,
                    )
                    if matched is not None:
                        del active[sku]
                    answer = {"accepted": matched}
        state["clock"] = max(state["clock"], t)
        if op != "revoke" and now is None:
            need(t <= clock() < data["until"])
        conn.execute(
            "INSERT OR REPLACE INTO local_watch VALUES(1,?)", (json.dumps(state),)
        )
        return answer


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("db", type=Path)
    subs = p.add_subparsers(dest="op", required=True)
    for op in ("join", "revoke", "check", "accept"):
        a = subs.add_parser(op, allow_abbrev=False)
        if op != "revoke":
            a.add_argument("packet", type=Path)
            a.add_argument("head", type=Path)
        if op == "join":
            a.add_argument("prefs", type=Path)
            a.add_argument("--consent", action="store_true", required=True)
        if op in ("revoke", "accept"):
            a.add_argument("sku")
        if op == "accept":
            a.add_argument("quote", type=Path)
    args = vars(p.parse_args())
    try:
        for key in ("packet", "head", "prefs", "quote"):
            if key in args:
                args[key] = feed.read(args[key])
        if "prefs" in args:
            need(len(args["prefs"]) <= u.LIMIT)
            args["prefs"] = json.loads(args["prefs"], object_pairs_hook=u.unique)
        print(json.dumps(apply(**args)))
    except (
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
        OSError,
        sqlite3.Error,
    ):
        p.error(feed.ERROR)


if __name__ == "__main__":
    main()

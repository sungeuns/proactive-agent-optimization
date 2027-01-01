"""Close a specified set of local watches after one fresh, independent quote."""

import argparse
import json
import os
import runpy
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_resume_device as device
else:
    device = SimpleNamespace(
        **runpy.run_path(str(Path(__file__).with_name("device.py")))
    )

feed = device.feed
u = feed.u
need = feed.need


def accept(db, packet, head, quote, requested, *, now=None):
    """Require a previously checked revision. Re-evaluate consent inside the write lock."""
    path = Path(db).absolute()
    need(path.is_file() and not path.is_symlink())
    info = path.stat()
    need(info.st_nlink == 1)
    if os.name == "posix":
        need(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0)
    need(
        type(requested) is list
        and 1 <= len(requested) <= 128
        and all(type(k) is str for k in requested)
    )
    need(len(set(requested)) == len(requested))
    data = feed.fresh(packet, head, now if now is not None else device.clock())
    shop, zone, rev, lines = u.catalog(quote)
    need((shop, zone, rev) == (data["shop"], data["zone"], data["revision"]))
    need(set(requested) <= lines.keys() and lines.keys() <= data["items"].keys())
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as conn, conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT body FROM local_watch WHERE id=1").fetchone()
        need(row)
        state = json.loads(row[0], object_pairs_hook=u.unique)
        t = now if now is not None else device.clock()
        need(data["issued"] <= t < data["until"] and u.integer(state["clock"], 1, t))
        need(
            state["scope"] == [shop, zone, data["first"]]
            and state["current"] == rev
            and state["digest"] == u.unpack(head)["digest"]
        )
        active = state["watches"]
        need(type(active) is dict and len(active) <= 128)
        approved = []
        for k in requested:
            if k not in active or lines[k] != data["items"][k]:
                continue
            w = active[k]
            need(w["sku"] == k)
            if w["joined"] == rev:
                continue
            index = feed.witness(data, k, w["joined"], w["cap"], w["mode"])
            if index is not None:
                approved.append(
                    {
                        "sku": k,
                        "total": feed.total(lines[k]),
                        "revision": rev,
                        "witness": index,
                    }
                )
                del active[k]
        state["clock"] = t
        conn.execute("UPDATE local_watch SET body=? WHERE id=1", (json.dumps(state),))
        if now is None:
            need(t <= device.clock() < data["until"])
    return {"accepted": approved}


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("db", "packet", "head", "quote", "requested"):
        ap.add_argument(name, type=Path)
    a = ap.parse_args()
    try:
        keys = u.read(a.requested)
        need(len(keys) <= u.LIMIT)
        result = accept(
            a.db, feed.read(a.packet), u.read(a.head), u.read(a.quote), json.loads(keys)
        )
        print(json.dumps(result))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
    ):
        ap.error(feed.ERROR)


if __name__ == "__main__":
    main()

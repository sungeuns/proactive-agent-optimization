"""Trusted local replay adapter. No network, cart, notification or purchase."""

import argparse
import json
import os
import sqlite3
import stat
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools import lantern_circle as gate


def unique(pairs):
    obj = dict(pairs)
    gate.need(len(obj) == len(pairs))
    return obj


def initialize(directory, source, ev):
    gate.need(set(ev) == {"op", "shop", "price", "at", "until", "ceilings"})
    watches = ev["ceilings"]
    gate.need(type(watches) is dict and 1 <= len(watches) <= 10000)
    gate.need(
        gate.integer(ev["price"], 10**12) >= 1
        and all(gate.integer(n, 10**12) > 0 for n in watches.values())
    )
    for k in watches:
        gate.identifier(k)
    gate.need(gate.integer(ev["at"]) < gate.integer(ev["until"]))
    directory.mkdir(mode=0o700)
    # A cooperating host would already have the owner's authorization store.
    with closing(sqlite3.connect(directory / "personal.sqlite")) as db, db:
        db.execute(
            "CREATE TABLE permissions(shop TEXT, slot TEXT PRIMARY KEY, ceiling INTEGER)"
        )
        db.executemany(
            "INSERT INTO permissions VALUES(?,?,?)",
            [(source, k, n) for k, n in watches.items()],
        )
    with closing(sqlite3.connect(directory / "routing.sqlite")) as db:
        gate.register(
            db,
            source,
            "local",
            watches.items(),
            first=ev["price"],
            at=ev["at"],
            until=ev["until"],
        )
    return {"opened": len(watches)}


def step(directory, line):
    gate.need(type(line) is bytes and 1 <= len(line) <= 262144)
    ev = json.loads(line.decode("utf-8"), object_pairs_hook=unique)
    gate.need(type(ev) is dict)
    source = gate.identifier(ev["shop"])
    if ev["op"] == "open":
        return initialize(directory, source, ev)
    meta = directory.lstat()
    gate.need(
        stat.S_ISDIR(meta.st_mode)
        and meta.st_mode & 0o077 == 0
        and meta.st_uid == os.getuid()
    )

    def connect(name):
        path = directory / (name + ".sqlite")
        gate.need(stat.S_ISREG(path.lstat().st_mode))
        return closing(sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True))

    with connect("personal") as private, connect("routing") as idx:

        def ceiling(slot):
            row = private.execute(
                "SELECT ceiling FROM permissions WHERE shop=? AND slot=?",
                (source, slot),
            ).fetchone()
            return None if row is None else row[0]

        if ev["op"] == "withdraw":
            gate.need(set(ev) == {"op", "shop", "slot"})
            slot = gate.identifier(ev["slot"])
            with private:
                private.execute(
                    "DELETE FROM permissions WHERE shop=? AND slot=?", (source, slot)
                )
            gate.revoke(idx, source, slot)
            return {"withdrawn": True}
        gate.need(
            ev["op"] == "observe"
            and set(ev) == {"op", "shop", "price", "at"}
            and gate.integer(ev["price"], 10**12) > 0
        )
        scanned, claimed = gate.select(
            idx,
            source,
            amount=ev["price"],
            at=ev["at"],
            changed=True,
            permitted=lambda slot: ceiling(slot) is not None,
            accept=lambda slot, n: ceiling(slot) >= n,
        )
        return {"examined": scanned, "check_privately": list(claimed)}


def run(stream, state):
    while raw := stream.readline(262145):
        result = step(state, raw)
        print(json.dumps(result, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--state",
        type=Path,
        help="New private directory on open, same private directory after restart. Read NDJSON from stdin.",
    )
    args = cli.parse_args()
    try:
        if args.state is not None:
            run(sys.stdin.buffer, args.state)
        else:
            with (
                TemporaryDirectory() as tmp,
                Path(__file__).with_suffix(".ndjson").open("rb") as demo,
            ):
                run(demo, Path(tmp) / "local")
    except (
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
        OSError,
        sqlite3.Error,
        OverflowError,
    ):
        cli.exit(
            2, "입력, 동의 기록 또는 시각을 확인하세요. 앞서 처리한 행은 유지됩니다.\n"
        )

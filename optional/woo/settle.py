"""Hold a real anonymous cart open across a second PHP process's packing option save."""

import argparse
import json
import os
import select
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import scarcity as lab

REPORT = lab.REPORT.with_name("settle-woo.json")
ROLE = "if ($role==='settle') {require __DIR__.'/settle.php'; exit(1);}\n"
UPDATE = "cart/update-customer"
ADD = "cart/add-item"


def cases():
    for auto in (True, False):
        for path in ("address", "final"):
            for warm in (False, True):
                for mode in ("normal", "key", "both", "db"):
                    yield (auto, path, warm, mode, "before", "rise")
    for auto in (True, False):
        for edit in (
            "lower",
            "same",
            "repeat",
            "rollback",
            "restore",
            "timeout",
            "race",
        ):
            yield (auto, "final", True, "normal", "before", edit)
        for phase in ("fee", "after"):
            for mode in ("normal", "both", "db"):
                yield (auto, "final", False, mode, phase, "rise")


def writes(edit):
    return {
        "lower": [[0]],
        "same": [[0]],
        "repeat": [[2200, 2200]],
        "restore": [[2200, 0]],
        "race": [[1100], [2200]],
    }.get(edit, [[2200]])


SNAPSHOT = REPORT.with_name("settle-woo-snapshot.json")


def snapshot_cases():
    for auto in (True, False):
        for mode in ("normal", "both", "db"):
            for isolation in ("committed", "repeatable"):
                yield (auto, "final", False, mode, "before", isolation)


def measure(*, snapshot=False):
    rows = []
    sessions = set()
    with (
        patch.object(lab, "ROLE", lab.ROLE + ROLE),
        patch.object(lab, "ENTRY", lab.ENTRY + lab.ENTRY.replace("scarcity", "settle")),
        lab.shop() as ask,
        ThreadPoolExecutor(3) as pool,
        tempfile.TemporaryDirectory(prefix="ow-settle-", dir="/tmp") as tmp,
    ):
        versions = ask("versions")
        root = Path(tmp)
        for name in ("ready", "go"):
            os.mkfifo(root / name, mode=0o600)
        ready = os.open(root / "ready", os.O_RDWR)
        go = os.open(root / "go", os.O_RDWR)

        def rest(path, key=None, **kw):
            event = ask("settle", op="rest", path=path, key=key, **kw)
            require(event["key"])
            if key is None:
                require(event["key"] not in sessions)
                sessions.add(event["key"])
            return event["summary"], event["key"]

        def fresh():
            empty, key = rest("cart")
            addr, key = rest(UPDATE, key)
            add, key = rest(ADD, key)
            return [empty, addr, add], key

        try:
            for seq, case in enumerate(snapshot_cases() if snapshot else cases()):
                auto, path, warm, mode, phase, edit = case
                initial = 2200 if edit == "lower" else 0
                setup = ask("settle", op="reset", autoload=auto, initial=initial)
                if path == "address":
                    empty, key = rest("cart")
                    prep = [empty]
                else:
                    prep, key = fresh()
                in_flight = pool.submit(
                    rest,
                    UPDATE if path == "address" else "cart",
                    key,
                    warm=warm,
                    mode=mode,
                    phase=phase,
                    timeout=edit == "timeout",
                    snapshot=edit if snapshot else None,
                    dir=tmp,
                    seq=seq,
                )
                if not select.select([ready], [], [], 4)[0]:
                    in_flight.result(5)
                    raise RuntimeError("The request never reached its expected hook")
                frame = os.read(ready, 64)
                woke = time.monotonic_ns()
                require(frame == f"{seq}\n".encode())
                if edit == "timeout":
                    in_flight.result(3)
                jobs = [
                    pool.submit(
                        ask,
                        "settle",
                        op="save",
                        rollback=edit == "rollback",
                        values=values,
                    )
                    for values in writes(edit)
                ]
                changed = [job.result(5) for job in jobs]
                release = time.monotonic_ns()
                if edit != "timeout":
                    require(os.write(go, frame) == len(frame))
                blocked, key = in_flight.result(3)
                follow, key = rest(ADD if path == "address" else "cart", key)
                independent, _ = fresh()
                rows.append(
                    {
                        "case": case,
                        "setup": setup,
                        "prep": prep,
                        "woke": woke,
                        "edits": changed,
                        "release": release,
                        "blocked": blocked,
                        "follow": follow,
                        "independent": independent,
                    }
                )
                print(
                    seq,
                    *case,
                    blocked["hint"],
                    blocked["cart"],
                    follow["cart"],
                    flush=True,
                )
            inventory = ask("scarcity", op="inventory")
        finally:
            os.close(ready)
            os.close(go)
    return {
        "versions": versions,
        "rows": rows,
        "opened": len(sessions),
        "inventory": {
            key: inventory[key]
            for key in ("units", "stored", "held", "reservations", "orders")
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", required=True, action="store_true")
    cli.add_argument("--snapshot", action="store_true")
    snapshot = cli.parse_args().snapshot
    (SNAPSHOT if snapshot else REPORT).write_text(
        json.dumps(measure(snapshot=snapshot), separators=(",", ":")) + "\n"
    )

"""Crash actual child processes using temporary ledgers and wholly synthetic sale events."""

import argparse
import hashlib
import json
import multiprocessing
import os
import sqlite3
from pathlib import Path
from unittest.mock import patch

from tests.test_catch_renew_delivery import PrivateWatch, cart, d, packet
from tools import offerwatch_renew_recover as recovery

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "results/measured/catch-renew-recover.json"
PLAN = ROOT / "research/catch-renew-recover-plan.ko.md"
EXIT_CODE = 47
# Independent expectations per crash point, in order of attempts.
# Each value is (quarantined, confirmed).
EXPECTED = {
    "claim": (0, 0),
    "arm": (0, 0),
    "once_uncommitted": (0, 0),
    "once": (1, 0),
    "both": (2, 0),
    "finish_uncommitted": (1, 0),
    "finish": (0, 1),
    "recover_uncommitted": (1, 0),
}


class CrashBeforeCommit(sqlite3.Connection):
    def execute(self, sql, *args):
        cursor = super().execute(sql, *args)
        if sql.startswith("UPDATE watch SET body="):
            os._exit(EXIT_CODE)
        return cursor


def interrupt(action, *args, **kwargs):
    original = sqlite3.connect
    with patch.object(
        sqlite3,
        "connect",
        lambda *a, **kw: original(*a, **kw, factory=CrashBeforeCommit),
    ):
        action(*args, **kwargs)
    raise RuntimeError("Expected ledger UPDATE")


def worker(path, point, order):
    x = PrivateWatch()
    x.setUp()
    # Child writes only the parent's private fixture and returns no ticket.
    x.doCleanups()
    x.path = path
    x.stamp = 20025
    ticket = x.claim(limit=2)["ticket"]
    if point == "claim":
        os._exit(EXIT_CODE)
    x.stamp = 20325
    x.arm(ticket, entries={k: cart(k) for k in order})
    if point == "arm":
        os._exit(EXIT_CODE)
    x.stamp = 20330
    if point == "once_uncommitted":
        interrupt(x.once, ticket, order[0])
    x.once(ticket, order[0])
    if point == "both":
        x.once(ticket, order[1])
    elif point in ("finish", "finish_uncommitted"):
        x.stamp = 23420
        receipt = {
            "first_ms": 20400,
            "last_ms": 23400,
            "clear_ms": 23410,
            "total": 99000,
        }
        if point == "finish_uncommitted":
            interrupt(x.finish, ticket, receipts={order[0]: receipt})
        x.finish(ticket, receipts={order[0]: receipt})
    elif point != "once":
        raise ValueError("Unknown crash point")
    os._exit(EXIT_CODE)


def recovering_worker(path):
    # The first worker has already exited. There is no transport to revoke.
    opts = {
        "store": "local",
        "scope": "fixture",
        "clock": lambda: 23500,
        "consent": True,
    }
    revision = recovery.inspect(path, **opts)["snapshot"]
    interrupt(
        recovery.recover,
        path,
        snapshot=revision,
        prior_fenced=True,
        send_revoked=True,
        **opts,
    )


def crash(fn, *args):
    p = multiprocessing.get_context("spawn").Process(target=fn, args=args)
    p.start()
    try:
        p.join(15)
        if p.is_alive():
            p.kill()
            p.join()
            raise TimeoutError("Worker did not exit")
        d.need(p.exitcode == EXIT_CODE)
    finally:
        p.close()


def trial(point, order):
    x = PrivateWatch()
    x.setUp()
    try:
        x.start(watches=x.watches)
        crash(
            worker, x.path, "once" if point == "recover_uncommitted" else point, order
        )
        if point == "recover_uncommitted":
            crash(recovering_worker, x.path)
        read = x.fetch(at=24000)
        data = packet(read)
        x.stamp = read.observed_ms
        blocked, confirmed = EXPECTED[point]
        status = d.status(x.path, **x.base)
        x.assertEqual(
            status, {"pending": not confirmed, "blocked": 0, "confirmed": confirmed}
        )
        pending_before = status["pending"]
        if confirmed:
            with x.assertRaises(ValueError):
                recovery.inspect(x.path, **x.grant)
            with x.assertRaises(ValueError):
                recovery.recover(
                    x.path,
                    snapshot="0" * 64,
                    prior_fenced=True,
                    send_revoked=True,
                    **x.grant,
                )
        else:
            with x.assertRaises(ValueError):
                x.claim(read, data, limit=2)
            report = recovery.inspect(x.path, **x.grant)
            x.assertEqual((report["reserved"], report["attempted"]), (2, blocked))
            status = recovery.recover(
                x.path,
                snapshot=report["snapshot"],
                prior_fenced=True,
                send_revoked=True,
                **x.grant,
            )
        x.assertEqual(
            status, {"pending": False, "blocked": blocked, "confirmed": confirmed}
        )
        selected = x.claim(read, data, limit=2)
        x.assertEqual(selected["check"], sorted(order[blocked + confirmed :]))
        x.assertEqual(selected["deferred"], [])
        return {
            "case": point,
            "order": order,
            "pending_before": pending_before,
            "recheck": selected["check"],
            **status,
        }
    finally:
        x.doCleanups()


def measure():
    return [trial(point, order) for point in EXPECTED for order in ("AB", "BA")]


def encode(rows):
    checks = []
    for point, (blocked, confirmed) in EXPECTED.items():
        for order in ("AB", "BA"):
            checks.append(
                {
                    "case": point,
                    "order": order,
                    "recheck": sorted(order[blocked + confirmed :]),
                    "pending_before": not confirmed,
                    "pending": False,
                    "blocked": blocked,
                    "confirmed": confirmed,
                }
            )
    d.need(d.w.encode(rows) == d.w.encode(checks))
    files = [
        PLAN,
        Path(__file__).resolve(),
        *(
            ROOT / p
            for p in (
                "tools/offerwatch_renew_recover.py",
                "tools/offerwatch_renew_delivery.py",
                "tools/offerwatch_catch_seen.py",
                "tools/offerwatch_catch_renew.py",
                "tools/offerwatch_renew_calendar.py",
                "tests/test_catch_renew_delivery.py",
                "tests/test_catch_renew.py",
            )
        ),
    ]
    result = {
        "inputs_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files
        },
        "mode": "local-process-exit-synthetic-prices-and-receipts",
        "trials": rows,
        "totals": {
            "ledgers": len(rows),
            "worker_exits": len(rows)
            + sum(r["case"] == "recover_uncommitted" for r in rows),
            "pending_before": sum(r["pending_before"] for r in rows),
            "recheck_after_recovery": sum(
                len(r["recheck"]) for r in rows if r["pending_before"]
            ),
            "quarantined": sum(r["blocked"] for r in rows),
            "confirmed_before": sum(r["confirmed"] for r in rows),
            "screens": 0,
        },
    }
    return (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        raw = encode(measure())
        with OUTPUT.open("xb") as file:
            file.write(raw)
    else:
        raw = OUTPUT.read_bytes()
        d.need(raw == encode(measure() if args.replay else d.w.read(raw)["trials"]))
    print(d.w.encode(d.w.read(raw)["totals"]))


if __name__ == "__main__":
    main()

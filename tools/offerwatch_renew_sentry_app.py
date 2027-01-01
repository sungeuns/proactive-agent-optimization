"""Offline practice and private Runner commands with a separate public MCP server."""

import sys
import tempfile
from pathlib import Path

from tools import offerwatch_renew_sentry_client as client

r, w, show, need = client.r, client.w, client.show, client.need


def publish(file, key, row):
    temp = file.with_suffix(".pending")
    with temp.open("x", encoding="ascii") as stream:
        stream.write(r.csv(key, [row]))
    temp.replace(file)


def example(folder, zone, stamp):
    """Controlled seller history and a simulated cart only for the disposable example."""
    key = ["PocketLab", "CL-101", zone]
    file, db = folder / (zone + ".csv"), folder / (zone + ".db")
    rows = [
        [i, stamp - 4000 + i * 1000, u, 4000, True, stamp + 23000]
        for i, u in enumerate((95000, 100000, 96000), 1)
    ]
    w.start(db, r.csv(key, rows[:1]), 100000, True)
    pending = r.visit(db, [{"format": "csv", "body": r.csv(key, rows)}])
    need(pending["status"] == "ask")
    cart = {
        "scope": key,
        "ticket": pending["ticket"],
        "revision": 3,
        "unit": 96000,
        "fee": 4000,
        "available": True,
        "checked": w.now(),
        "until": stamp + 23000,
    }
    need(w.confirm(db, cart)["status"] == "ready")
    publish(file, key, rows[-1])
    return key, file, db


def demonstration(app):
    cases = []
    with tempfile.TemporaryDirectory() as tmp:
        for zone in ("63122", "04524"):
            key, file, db = example(Path(tmp).resolve(), zone, w.now())
            with client.Source(app, file) as source:
                grant = show.claim(db, 6500)
                guard = client.Guard(db, grant, source)
                need(guard.check())
                fee = 4000 + (zone == "63122")
                stamp = w.now()
                publish(file, key, [4, stamp, 96000, fee, True, stamp + 26000])
                keep = guard.check(wait_ms=1800)
                need(source.notifications and keep == (fee == 4000))
                if keep:
                    guard.stop("demo-end")
                need(w.inbox(db) == w.EMPTY and not show.check(db, grant))
                cases.append(
                    {
                        "zone": zone,
                        "at_claim": 100000,
                        "new_total": 96000 + fee,
                        "action": "keep" if keep else "cancel",
                        "updates": source.notifications,
                        "reads": source.reads,
                    }
                )
    return {"demo": cases, "cart": "simulated", "alerts": 0, "orders": 0}


def main(args=None):
    args = sys.argv[1:] if args is None else args
    if args[:1] == ["public"]:
        return client.seller.main(args[1:])
    if args == ["demo"]:
        try:
            print(w.p.pack(demonstration(Path(sys.argv[0]).resolve(strict=True))))
            return 0
        except r.ERRORS + (RuntimeError,):
            print('{"status":"hold"}')
            return 2
    if args in ([], ["--help"], ["-h"]):
        print(
            "OfferWatch Sentry   demo | public /ABSOLUTE/REGIONAL.csv | runner COMMAND"
        )
        return 0
    if args[0] == "runner":
        return r.main(args[1:])
    return 2

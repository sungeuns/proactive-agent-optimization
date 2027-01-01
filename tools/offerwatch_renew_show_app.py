"""Opt-in, single-watch pilot for a trusted local display host. No network I/O."""

import argparse
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from tools import offerwatch_renew_pocket_app as pocket
from tools import offerwatch_renew_show as show

watch = show.watch
PASSTHROUGH = ("start", "sync", "confirm", "read", "revoke", "mcp", "publish")


def inspect(text):
    """Budgets that re-entered since registration. Historical, no freshness claim."""
    watch.need(not text.lstrip().startswith("{"))
    _, rows = watch.parse(text)
    first, last = rows[0], rows[-1]
    watch.need(len(rows) >= 2)
    missing = last[0] - first[0] + 1 - len(rows)
    out = {"missing": missing, "rows": len(rows)}
    if not first[4] or not last[4]:
        return dict(out, status="unavailable")
    lower = max(first[2] + first[3], last[2] + last[3])
    top = max((r for r in rows[1:-1] if r[4]), key=lambda r: r[2] + r[3], default=None)
    if top and top[2] + top[3] > lower:
        return dict(
            out,
            status="observed",
            minimum=lower,
            maximum=top[2] + top[3] - 1,
            revision=top[0],
        )
    return dict(out, status="incomplete" if missing else "none_observed")


def demo():
    # Four relative prices from the isolated WooCommerce store. Fresh synthetic times.
    key = ["PocketLab", "CL-101", "63122"]
    base = watch.now() - 5000
    lines = [watch.postage.HEADER]
    for rev, (unit, fee) in enumerate(
        ((95000, 4000), (96000, 4000), (96000, 4001), (96000, 4000)), 1
    ):
        lines.append(
            ",".join(
                map(str, [*key, rev, base + 1000 * rev, unit, fee, 1, base + 30000])
            )
        )
    text = "\n".join(lines)
    with tempfile.TemporaryDirectory() as home:
        db = Path(home).resolve() / "show.db"
        watch.start(db, "\n".join(lines[:2]), 100000, True)
        request = watch.sync(db, text)
        ready = watch.confirm(
            db,
            {
                "ticket": request["ticket"],
                "scope": key,
                "revision": 4,
                "unit": 96000,
                "fee": 4000,
                "checked": watch.now(),
                "until": base + 30000,
                "available": True,
            },
        )
        old = show.claim(db, 5000)
        watch.need(show.release(db, old))
        new = show.claim(db, 5000)
        watch.need(
            old["owner"] != new["owner"]
            and old["event"] == new["event"]
            and show.check(db, new)
        )
        times = [watch.now()]
        while times[-1] - times[0] < 1040:
            time.sleep(0.04)
            stamp = watch.now()
            watch.need(0 < stamp - times[-1] <= 150)
            times.append(stamp)
        stale = show.finish(db, old, times)["status"]
        ack = show.finish(db, new, times)
        watch.need(
            ack["status"] == "confirmed" and show.receipt(db, new["event"]) == ack
        )
        return {
            "mode": "simulation",
            "screen": False,
            "cart": False,
            "budgets": inspect(text),
            "total": ready["total"],
            "stale": stale,
            "receipt": ack["status"],
            "next": show.claim(db)["status"],
        }


def run(op, args):
    if op == "demo":
        return demo()
    if op == "inspect":
        return inspect(watch.load(args.db))
    if op == "claim":
        return show.claim(args.db, args.ttl)
    handle = watch.postage.read(watch.load(args.handle))
    if op == "receipt":
        return show.receipt(args.db, handle["event"])
    if op == "finish":
        return show.finish(
            args.db, handle, watch.postage.read(watch.load(args.samples))
        )
    if op == "release":
        return {"status": "released" if show.release(args.db, handle) else "stale"}
    return {"status": "live" if show.check(args.db, handle) else "stale"}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in PASSTHROUGH:
        return pocket.main(argv)
    cli = argparse.ArgumentParser(
        description=__doc__,
        epilog="Also accepts Pocket commands " + ", ".join(PASSTHROUGH) + ".",
    )
    sub = cli.add_subparsers(dest="op", required=True)
    sub.add_parser("demo", help="synthetic cart and simulated timestamps only")
    sub.add_parser("inspect", help="historical range for a seller").add_argument(
        "db", metavar="history.csv"
    )
    claim = sub.add_parser("claim")
    claim.add_argument("db")
    claim.add_argument("ttl", type=int, nargs="?", default=2600)
    for name in ("check", "release", "finish", "receipt"):
        cmd = sub.add_parser(name)
        cmd.add_argument("db")
        cmd.add_argument("handle", metavar="handle.json")
        if name == "finish":
            cmd.add_argument("samples", metavar="samples.json")
    args = cli.parse_args(argv)
    try:
        output = run(args.op, args)
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        OSError,
        RecursionError,
        sqlite3.Error,
    ):
        output = {"status": "hold"}
    print(watch.p.pack(output))
    return 2 if output.get("status") == "hold" else 0


if __name__ == "__main__":
    raise SystemExit(main())

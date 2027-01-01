"""Launchpad pilot. Only open a store link deliberately approved by the operator."""

import argparse
import re
import sqlite3
import sys
import time
from http.client import HTTPException

from . import offerwatch_renew_bulletin as api
from . import offerwatch_renew_bulletin_host as host
from . import offerwatch_renew_compact_measure as compact
from . import offerwatch_renew_watchlist as wire
from .offerwatch_renew_watchlist import require

MARK = api.CATALOG + "#offerwatch="


def decode(link):
    require(type(link) is str and len(link) <= 400)
    origin, sep, tail = link.partition(MARK)
    wire.host(origin)
    key, dot, sku = tail.partition(".")
    require(
        sep
        and dot
        and re.fullmatch(r"[1-9][0-9]{0,9}", key)
        and wire.SKU.fullmatch(sku)
    )
    return origin, wire.integer(int(key), 1, 2147483647), sku


def check(fetch):
    catalog = api.read(fetch, api.CATALOG)
    sales = api.read(fetch, api.BULLETIN)
    expected = {k: p for k, p in catalog.items.items() if p.sale is not None}
    require(
        not sales.more
        and sales.at >= catalog.at
        and sales.next == catalog.next
        and expected == sales.items
    )
    return {
        "status": "ready" if catalog.items else "empty",
        "listed": len(catalog.items),
        "active": len(expected),
        "next": sales.next,
    }


def parser():
    p = argparse.ArgumentParser(
        description="Launchpad · use only an approved store on a trusted device"
    )
    cmds = p.add_subparsers(dest="action", required=True)
    cmds.add_parser("check", help="read the public catalog and sales").add_argument(
        "origin"
    )
    cmds.add_parser("inspect", help="read one link without saving it").add_argument(
        "link"
    )
    w = cmds.add_parser(
        "watch", help="enroll one private interest and follow this local list"
    )
    w.add_argument("link")
    w.add_argument(
        "--budget", type=int, required=True, help="maximum KRW including shipping"
    )
    w.add_argument("--hours", type=int, required=True, help="1 to 720")
    w.add_argument("--state", default=".offerwatch-bulletin")
    w.add_argument(
        "--seconds",
        type=int,
        choices=range(30, 3601),
        default=300,
        metavar="30..3600",
        help="normal refresh interval in seconds",
    )
    w.add_argument("--events", help="write only the short-lived local handoff")
    w.add_argument(
        "--notify", action="store_true", help="also submit a Linux desktop alert"
    )
    w.add_argument(
        "--register-only",
        action="store_true",
        help="leave delivery to a separate consumer",
    )
    return p


def execute(args, fetch=None, output=host.cli.emit, notify=wire.desktop, limit=None):
    if args.action == "check":
        origin = args.origin
        wire.host(origin)
    else:
        origin, pid, sku = decode(args.link)
    if fetch is None:

        def fetch(path):
            return api.transport(origin, path)

    if args.action == "check":
        summary = check(fetch)
        output(summary)
        return int(summary["listed"] == 0)
    if args.action == "watch":
        wire.integer(args.budget)
        wire.integer(args.hours, 1, 720)
        require(not args.register_only or (args.events is None and not args.notify))
        require(args.events is None or args.events)
    page = api.read(fetch, api.CATALOG)
    item = page.items.get(pid)
    require(item and item.sku == sku)
    if args.action == "inspect":
        output(
            {
                "origin": origin,
                "id": pid,
                "sku": sku,
                "total_krw": item.total,
                "shipping_krw": item.fee,
                "in_stock": item.stock,
                "at": page.at,
                "regular": item.sale is None and item.live == item.regular,
            }
        )
        return 0
    request = {"id": pid, "sku": sku, "budget": args.budget, "hours": args.hours}
    events = host.private(args.events, True) if args.events else None

    def deliver(event):
        if events:
            host.pulse(events, event)
        else:
            output(event)

    with host.state(args.state, origin) as db:
        output(api.enroll(db, [request], page, time.time()))
        if not args.register_only:
            api.run(
                db, fetch, deliver, args.seconds, notify if args.notify else None, limit
            )
    return 0


def main():
    action = sys.argv[1:2]
    if action == ["timing"]:
        from . import offerwatch_renew_launch_plan

        return offerwatch_renew_launch_plan.main(sys.argv[2:])
    if action == ["shortlist"]:
        from . import offerwatch_renew_launch_rank

        return offerwatch_renew_launch_rank.main(sys.argv[2:])
    if action in (["--help"], ["-h"]):
        parser().print_help()
        print("timing --seconds 300 --lead 270 --duration 30 · local schedule model")
        print("shortlist --limit N < views.csv · local aggregate counts only")
    if action not in (["check"], ["watch"], ["inspect"]):
        return compact.main()
    try:
        return execute(parser().parse_args())
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, HTTPException, sqlite3.Error, RecursionError) as exc:
        print(
            "Check store, link, stock, regular price, budget, expiry and local state. Confirm status before retrying.",
            type(exc).__name__,
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())

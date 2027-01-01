"""Connect a KRW price file to a local agent, with no upload or account setup."""

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import offerwatch_renew_connect_claim as guard
from . import offerwatch_renew_connect_pair as pair
from . import offerwatch_renew_connect_woo as woo

agent = guard.agent
source, need, origin = agent.source, agent.need, agent.origin
ERRORS = agent.ERRORS + (sqlite3.Error,)


def emit(o):
    print(agent.encode(o), flush=True)


def inspect(path):
    rows, issues = source.inspect(agent.stable(path.absolute(), source.MAX_BYTES)[0])
    return {
        "usable": len(rows),
        "scheduled": sum(x[2] is not None for x in rows.values()),
        "out_of_stock": sum(x[4] == "out_of_stock" for x in rows.values()),
        "held": len(issues),
        "reasons": dict(Counter(issues.values())),
        "firstIssues": sorted(issues.items())[:20],
    }


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def demo_files(start):
    head = "id\tprice\tsale_price\tsale_price_effective_date\tavailability\tshipping\n"
    span = iso(start) + "/" + iso(start + 3)
    body = head + f"MUG\t110000 KRW\t95000 KRW\t{span}\tin_stock\tKR:::5000 KRW\n"
    body += f"OTHER\t120000 KRW\t91000 KRW\t{span}\tout_of_stock\tKR:::0 KRW\n"
    return body, agent.encode(
        {"until": start + 5, "items": [["MUG", 100000], ["OTHER", 110000]]}
    )


def demo():
    with tempfile.TemporaryDirectory() as d:
        start = agent.now() + 2
        seller, watch, db = [
            Path(d) / n for n in ("products.tsv", "watch.json", "proof.db")
        ]
        body, control = demo_files(start)
        seller.write_text(body, encoding="utf-8")
        watch.write_text(control, encoding="utf-8")
        local = agent.Local(seller, watch)
        before = json.loads(local.read())
        need(before["next"] == start and not before["review"])
        emit({"demo": "waiting", "in_seconds": start - agent.now()})
        time.sleep(max(0, start - time.time() + 0.01))
        current = json.loads(local.read())
        need(len(current["review"]) == 1)
        slot, key, until = current["review"][0]
        quote = {
            "slot": slot,
            "key": key,
            "id": "MUG",
            "stock": True,
            "total": 100000,
            "seen": guard.millis(),
            "expires": until * 1000,
        }
        result = guard.claim(local, db, quote)
        again = guard.claim(agent.Local(seller, watch), db, quote)
        watch.write_text('{"until":' + str(until) + ',"items":[]}', encoding="utf-8")
        emit(
            {
                "demo": "synthetic_cart",
                "decision": result["action"],
                "total": result["total"],
                "replay": again["action"],
                "afterCancel": json.loads(local.read())["state"],
                "delivered": False,
            }
        )


def config(local):
    need(json.loads(local.read())["state"] == "watching")
    path = Path(sys.argv[0]).absolute()
    need(path.suffix in (".zip", ".pyz") and path.is_file())
    return {
        "mcpServers": {
            "offerwatch": {
                "command": sys.executable,
                "args": [
                    "-I",
                    "-B",
                    "-S",
                    str(path),
                    "serve",
                    str(local.seller),
                    "--watch",
                    str(local.owner),
                ],
            }
        }
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="op")
    sub.add_parser("demo")
    domestic = sub.add_parser(
        "woo-kr", help="KST, KRW and fixed domestic shipping only. Print a minimal TSV."
    )
    domestic.add_argument("products", type=Path)
    domestic.add_argument("--shipping", type=int, required=True)
    domestic.add_argument(
        "--google",
        type=Path,
        help="Require an identical, same-edition Google product array (default gla_ID).",
    )
    for name in ("inspect", "config", "serve", "status", "follow", "claim"):
        cmd = sub.add_parser(name)
        cmd.add_argument("products", nargs="?", type=Path, default=Path("products.tsv"))
        if name != "inspect":
            cmd.add_argument("--watch", type=Path, default=Path("watch.json"))
        if name == "claim":
            cmd.add_argument("--db", type=Path, required=True)
    a = p.parse_args()
    try:
        if a.op in (None, "demo"):
            return demo()
        if a.op == "woo-kr":
            seller = a.products.absolute()
            raw, stamp = agent.stable(seller, source.MAX_BYTES)
            if a.google:
                path = a.google.absolute()
                secondary, second = agent.stable(path, source.MAX_BYTES)
                output = pair.convert(raw, secondary, a.shipping)
                need(agent.checked(path, source.MAX_BYTES) == second)
            else:
                output = woo.convert(raw, a.shipping)
            need(agent.checked(seller, source.MAX_BYTES) == stamp)
            sys.stdout.buffer.write(output)
            return 0
        if a.op == "inspect":
            emit(inspect(a.products))
            return 0
        if a.op == "serve":
            origin.serve(
                agent.Session(a.products, a.watch), sys.stdin.buffer, sys.stdout.buffer
            )
            return 0
        local = agent.Local(a.products, a.watch)
        if a.op == "config":
            emit(config(local))
        if a.op == "claim":
            raw = sys.stdin.buffer.readline(4097)
            need(len(raw) <= 4096)
            emit(
                guard.claim(
                    local,
                    a.db,
                    json.loads(
                        raw.decode("utf8"),
                        object_pairs_hook=source.unique,
                        parse_constant=source.bad,
                    ),
                )
            )
        if a.op == "status":
            print(local.read())
        if a.op == "follow":
            at = 0
            while True:
                state = local.read()
                if at != local.at:
                    print(state, flush=True)
                    at = local.at
                if local.snapshot["state"] == "stopped":
                    return 0
                time.sleep(0.1)
    except ERRORS:
        print(
            '{"action":"hold","error":"Check the local source, watch, time and private proof."}',
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""FirstStock seller export, agent replay and local public MCP resource."""

import argparse
import json
import re
import sys
import time
from pathlib import Path

from . import offerwatch_renew_firststock_public as public

need = public.need
MAX = 4194304
HEADER = "seq,at,sku,price,shipping,until,stock"


def example():
    out = [HEADER]
    o, u = "out", "unknown"
    rows = [
        [95000] * 8,
        [95001, o, u, o, 95000, 95001, 95001, 95000],
        [95000, 95000, u, 95001, 95000, 95001, 95000, o],
        [95000] * 5 + [95001, o, u],
    ]
    for i, row in enumerate(rows):
        for j, x in enumerate(row):
            p, fee, status = (x, 5000, "in") if type(x) is int else ("", "", x)
            out.append(
                f"{i + 1},{1900000000 + 10 * i},ITEM-{j},{p},{fee},1900000120,{status}"
            )
    return ("\n".join(out) + "\n").encode()


def read(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    need(2 <= len(lines) <= 50001 and lines[0] == HEADER)
    history = {}
    board = stamp = count = 0
    for line in lines[1:]:
        s, t, sku, p, f, u, status = line.split(",")
        public.app.base.label(sku)
        need(status in public.STATE)
        if status != "in":
            need(p == f == "")
        nums = (s, t, p, f, u) if status == "in" else (s, t, u)
        need(all(re.fullmatch("0|[1-9][0-9]{0,9}", v) for v in nums))
        seq, at = int(s), int(t)
        row = [seq, at, int(p) if p else None, int(f) if f else None, int(u), status]
        public.check_head(seq, at, status, *row[2:5])
        if seq != board:
            need(seq == board + 1 and at >= stamp and count == len(history))
            board, stamp, count = seq, at, 0
        need(at == stamp)
        if board == 1:
            need(sku not in history and len(history) < 1000)
            history[sku] = []
        need(sku in history and len(history[sku]) == board - 1)
        history[sku].append(row)
        count += 1
    need(count == len(history))
    return dict(sorted(history.items()))


def page(h, shop, through=None):
    latest = len(next(iter(h.values())))
    if through is not None:
        public.number(through, latest + 1)
    items = [public.publish(sku, rows[:through]) for sku, rows in h.items()]
    return public.catalog_page(shop, items)


def compare(h, limit, intent, delay=0, anchor=1):
    public.number(delay, 4102444801, 0)
    public.number(anchor, len(next(iter(h.values()))) + 1)
    public.number(limit, 2000000000)
    need(intent in public.INTENT)
    p = page(h, "trial")
    result = {}
    for mode in public.MEDIA:
        body = public.text(p, mode)
        _, edition, proofs = public.parse(body, mode)
        marks = {
            k: public.decide(
                proof, h[k][anchor - 1], limit, intent, (edition[1] + delay) * 1000
            )
            for k, proof in proofs.items()
        }
        found = {k: v for k, v in marks.items() if v}
        result[mode] = {
            "candidates": len(found),
            "reason": found,
            "bytes": len(body.encode()),
        }
    return result


def private_check(old, new, sku, intent, limit, t):
    """Only return a request to check a private cart. Enrollment is a local decision."""
    public.app.base.label(sku)
    public.number(limit, 2000000000)
    need(intent in public.INTENT)
    shop, version, prior = public.parse(old, "proof")
    now, latest, values = public.parse(new, "proof")
    need(shop == now and list(prior) == list(values) and sku in prior)
    need(latest[0] > version[0] or (latest == version and old == new))
    need(latest[1] >= version[1] and latest[1] * 1000 <= t)
    entry = prior[sku]
    selected = values[sku]
    anchor = entry["now"] + [entry["stock"]]
    choice = public.decide(selected, anchor, limit, intent, t)
    if choice is None:
        return {"action": "hold"}
    return {
        "action": "check_cart",
        "shop": shop,
        "sku": sku,
        "seq": latest[0],
        "reason": choice,
        "total": public.amount(selected["now"]),
        "before": selected["now"][4],
    }


def contents(path):
    with path.open("rb") as f:
        data = f.read(MAX + 1)
    need(len(data) <= MAX)
    return data


def main():
    if sys.argv[1:2] == ["mcp"]:
        from . import offerwatch_renew_firststock_mcp as mcp

        sys.argv.pop(1)
        return mcp.main()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", type=Path)
    p.add_argument("--emit", choices=("csv", "changes", *public.MEDIA))
    p.add_argument("--shop", default="trial")
    p.add_argument("--through", type=int)
    p.add_argument("--limit", type=int, default=100000)
    p.add_argument("--delay", type=int, default=0)
    p.add_argument("--enroll", type=int, default=1)
    p.add_argument("--intent", choices=public.INTENT, default="either")
    p.add_argument(
        "--saved",
        type=Path,
        help="local enrolled public proof, pass next proof on stdin",
    )
    p.add_argument("--sku")
    args = p.parse_args()
    try:
        if args.saved:
            need(
                not args.emit
                and args.sku
                and not args.csv
                and args.through is None
                and not args.delay
                and args.enroll == 1
            )
            raw = sys.stdin.buffer.read(MAX + 1)
            print(
                json.dumps(
                    private_check(
                        contents(args.saved).decode(),
                        raw.decode(),
                        args.sku,
                        args.intent,
                        args.limit,
                        time.time_ns() // 1000000,
                    )
                )
            )
            return 0
        need(not args.sku)
        h = read(contents(args.csv) if args.csv else example())
        if args.emit == "csv":
            need(not args.csv and args.through is None)
            sys.stdout.buffer.write(example())
        elif args.emit == "changes":
            from . import offerwatch_renew_firststock_changes as changes

            through = (
                args.through
                if args.through is not None
                else len(next(iter(h.values())))
            )
            need(through >= 2)
            raw = changes.packet(
                page(h, args.shop, through - 1), page(h, args.shop, through)
            ).encode()
            need(len(raw) <= 65536)
            sys.stdout.buffer.write(raw)
        elif args.emit:
            raw = public.text(page(h, args.shop, args.through), args.emit).encode()
            need(len(raw) <= MAX)
            sys.stdout.buffer.write(raw)
        else:
            need(args.through is None)
            print(
                json.dumps(
                    compare(h, args.limit, args.intent, args.delay, args.enroll),
                    indent=2,
                )
            )
    except (ValueError, KeyError, TypeError, RecursionError, IndexError, OSError):
        p.error("Check the price file, catalog versions, and watch settings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

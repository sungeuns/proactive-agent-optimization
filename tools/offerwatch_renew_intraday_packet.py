"""Bounded end times and prices for a fixed same-day duration. Offline pilot."""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

if __package__:
    from tools import offerwatch_renew_intraday_feed as feed
else:
    from importlib.util import module_from_spec, spec_from_file_location

    spec = spec_from_file_location(
        "feed", Path(__file__).resolve().with_name("feed.py")
    )
    feed = module_from_spec(spec)
    spec.loader.exec_module(feed)

api = feed.agent
need = api.need
D = api.a.DAY
LIMIT = 4096


def dump(obj):
    return json.dumps(obj, separators=(",", ":")).encode()


def packet(row, periods, minimum):
    """A public prefix of real intervals is not enough. Retain every needed price."""
    current = json.loads(api.daybook.encode(row, "json"))
    rows = api.spans.normalize(periods)
    need(not rows or rows[-1][1] <= row[4] % D)
    selected = api.spans.select(rows, minimum)
    moves = []
    t = p = 0
    for _, end, price, _ in selected:
        delta = [end - t, price - p]
        if moves and moves[-1][:2] == delta:
            moves[-1][-1] += 1
        else:
            moves.append([*delta, 1])
        t, p = end, price
    raw = dump({"current": current, "minimum_ms": minimum, "end_price_deltas": moves})
    need(len(raw) <= LIMIT)
    return raw


def decode(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    data = json.loads(raw)
    need(type(data) is dict)
    offer = api.daybook.decode(dump(data.get("current")))
    minimum, moves = data.get("minimum_ms"), data.get("end_price_deltas")
    api.spans.bounded(minimum, 1)
    need(type(moves) is list)
    rows = []
    t = p = 0
    for run in moves:
        need(type(run) is list and len(run) == 3 and all(type(x) is int for x in run))
        dt, dp, count = run
        need(minimum <= dt <= D and 1 <= count <= api.spans.MAX_ROWS - len(rows))
        need((not rows and dp > 0 and count == 1) or (rows and dp < 0))
        for _ in range(count):
            t += dt
            p += dp
            need(t <= offer[4] % D and 1 <= p <= 999999999)
            # Only the final minimum ms of that price are needed. This is a subinterval.
            rows.append([t - minimum, t, p, 1])
    need(packet(offer, rows, minimum) == raw)
    return offer, rows, minimum


def narrow(raw, d, at):
    """Private projection. Keep this output on the device, never return it to the seller."""
    row, rows, minimum = decode(raw)
    need(d["kind"] == "intraday-1" and d["active"] is True and d["include"] is True)
    need(d["scope"] == row[:3] and minimum == d["sustained"])
    need(
        row[6] == 1 and type(at) is int and at >= d["created"] and row[4] <= at < row[5]
    )
    today = at // D
    end = min(row[5], row[4] + 30001, (today + 1) * D)
    need(row[4] // D == today and d["claimed"] < today and end - at >= 1420)
    start = max(0, d["created"] - today * D)
    proof = next((x for x in rows if x[0] >= start and x[2] > d["cap"]), None)
    return api.encode(row, [proof] if proof else [], minimum, "json")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    ops = cli.add_subparsers(dest="op", required=True)
    make = ops.add_parser("publish")
    make.add_argument("csv", type=Path)
    make.add_argument("--minimum-ms", type=int, required=True)
    make.add_argument("--day", required=True)
    for op in ("inspect", "local"):
        p = ops.add_parser(op)
        p.add_argument("file", type=Path)
        if op == "local":
            p.add_argument("db", type=Path)
    args = cli.parse_args()
    try:
        if args.op == "publish":
            with args.csv.open("rb") as f:
                row, intervals = feed.parse(f.read(feed.LIMIT + 1))
            need(
                date.fromordinal(date(1970, 1, 1).toordinal() + row[4] // D).isoformat()
                == args.day
            )
            out = packet(row, intervals, args.minimum_ms)
        else:
            raw = api.load(args.file.absolute())
            if args.op == "inspect":
                row, rows, minimum = decode(raw)
                out = dump(
                    {
                        "scope": row[:3],
                        "minimum_ms": minimum,
                        "periods": len(rows),
                        "bytes": len(raw),
                        "sent": 0,
                    }
                )
            else:
                with api.db.device(args.db) as device:
                    out = narrow(raw, device, api.now())
        sys.stdout.buffer.write(out)
        return 0
    except api.ERRORS:
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

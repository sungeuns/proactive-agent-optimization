"""Offline research CLI for a single observed offer. No sends or orders."""

import argparse
import json
import sys
from pathlib import Path

if __package__:
    from . import offerwatch_renew_reprice_pilot as raw
    from . import offerwatch_renew_usual as model
    from . import offerwatch_renew_usual_dates as dates
    from .offerwatch_renew_reprice_duration import duration
else:
    import offerwatch_renew_reprice_pilot as raw
    import offerwatch_renew_usual as model
    import offerwatch_renew_usual_dates as dates
    from offerwatch_renew_reprice_duration import duration

DAY = 86400000
RECEIPTS = "shop,sku,zone,observed_ms,total_krw"
need = model.need
HOME = Path(__file__).resolve().parent
EX = HOME.parent / "examples" / "renew-usual" if __package__ else HOME


def digits(s):
    need(0 < len(s) <= 15 and s.isascii() and s.isdigit() and s == str(int(s)))
    return int(s)


def fetch(path, maxbytes=4096):
    with Path(path).open("rb") as f:
        result = f.read(maxbytes + 1)
    need(0 < len(result) <= maxbytes)
    return result


def records(data):
    need(type(data) is bytes and 0 < len(data) <= 16384)
    return data.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")


def compare(data, cap, minimum):
    values = model.read_days(data)
    history, now = values[:-1], values[-1]
    return {
        name: model.evaluate(
            history[-1], now, name, model.evidence(history, name), cap, minimum
        )
        for name in ("previous", "median", "week", "third")
    } | {"bounds": model.bounds(history)}


def hourly(data):
    """Use a strict majority of 24 scheduled UTC slots for each of seven days."""
    header, *lines = records(data)
    need(header == "day,hour,total_krw" and len(lines) == 168)
    days = []
    for j, line in enumerate(lines):
        day, hour, v = line.split(",")
        need(day == str(j // 24 - 7) and hour == str(j % 24))
        if j % 24 == 0:
            days.append([])
        x = None if not v else digits(v)
        need(x is None or model.amount(x))
        days[-1].append(x)
    return [
        sorted(sorted(fill if x is None else x for x in day)[11] for day in days)[2]
        for fill in (1, model.MAX)
    ]


def publish(data, terms, fmt):
    values = model.read_days(data)
    rows = raw.read_csv(terms)
    need(model.totals(rows) == (values[-2], values[-1]))
    if len(rows) == 2:
        need(rows[-1][4] - rows[0][4] == DAY)
    return model.publish(rows, fmt, "third", values[:-1])


def private(watch, scope):
    header, line = records(watch)
    parts = line.split(",")
    need(header == raw.WATCH and len(parts) == 7 and parts[:3] == scope)
    cap, minimum, seen, consent = map(digits, parts[3:])
    need(model.amount(cap) and model.amount(minimum) and seen > 0 and consent in (0, 1))
    return cap, minimum, seen, consent


def independent(data, latest):
    header, *lines = records(data)
    need(header == RECEIPTS and 1 <= len(lines) <= 7)
    values = [None] * 7
    last = -1
    for line in lines:
        cols = line.split(",")
        need(len(cols) == 5 and cols[:3] == latest[:3])
        moment, amt = map(digits, cols[3:])
        days, part = divmod(latest[4] - moment, DAY)
        index = 7 - days
        need(not part and last < index < 7 and model.amount(amt))
        last = index
        values[index] = amt
    return values


def check(packet, fmt, watch, receipts, cart, at, *, hint=None, limit=None):
    """Evidence from the buyer's own log is required. Fail closed on disagreements."""
    rows, facts = model.receive(packet, fmt, "third")
    latest = rows[-1]
    cap, minimum, seen, consent = private(watch, latest[:3])
    need(type(at) is int and at > 0)
    if not consent:
        return {"candidate": False, "reason": "revoked"}
    if (
        len(rows) != 2
        or rows[-1][4] - rows[0][4] != DAY
        or not model.bridge.proof(*rows, cap, seen, at, consent=True)
    ):
        return {"candidate": False, "reason": "no_new_crossing"}
    prev, current = model.totals(rows)
    seller = model.evaluate(prev, current, "third", facts, cap, minimum)
    if seller != "candidate":
        return {"candidate": False, "reason": "seller_" + seller}
    own = independent(receipts, latest)
    if own[-1] is None:
        return {"candidate": False, "reason": "previous_unverified"}
    need((hint is None) == (limit is None))
    extra = {}
    if hint is not None:
        # The fixture loads a file once. Model a cap on consulted entries, not file I/O.
        result = dates.verify(hint, own[-1], current + minimum, own.__getitem__, limit)
        keep = set(result["read"]) | {6}
        own = [x if i in keep else None for i, x in enumerate(own)]
        extra = {"consulted": [i - 7 for i in result["read"]]}
    lo, hi = model.bounds(own)
    if own[-1] != prev or hi < facts[0] or lo > facts[-1]:
        return {"candidate": False, "reason": "history_conflict"}
    if model.evaluate(prev, current, "week", own, cap, minimum) != "candidate":
        return {"candidate": False, "reason": "unverified_history", **extra}
    (bill,) = raw.read_csv(cart)
    if (
        bill[:4] != latest[:4]
        or bill[5:8] != latest[5:8]
        or not latest[4] <= bill[4] <= at < bill[8]
    ):
        return {"candidate": False, "reason": "cart_mismatch"}
    ms = duration(min(latest[8], bill[8], latest[4] + 30001), at)
    if ms is None:
        return {"candidate": False, "reason": "expired_soon"}
    return {"candidate": True, "revision": latest[3], "timeoutMs": ms, **extra}


def demo():
    good = fetch(EX / "week.csv")
    bad = fetch(EX / "return.csv")
    need(compare(good, 100000, 5000)["third"] == "candidate")
    result = compare(bad, 100000, 5000)
    need(result["previous"] == "candidate" and result["third"] == "skip")
    for fmt in ("html", "json"):
        packet = publish(good, fetch(EX / "terms.csv"), fmt)
        inputs = [
            fetch(EX / name) for name in ("watch.csv", "receipts.csv", "cart.csv")
        ]
        need(
            check(packet, fmt, *inputs, 1800000001000)
            == {"candidate": True, "revision": 9, "timeoutMs": 3680}
        )
        inputs[1] = inputs[1].replace(b",105000", b",99000", 1)
        need(check(packet, fmt, *inputs, 1800000001000)["reason"] == "history_conflict")
    need(hourly(fetch(EX / "hours.csv", 16384)) == [100000, 100000])
    return {"confirmed": 1, "rebound": 0, "conflict": 0, "alerts": 0, "orders": 0}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--self-test", action="store_true")
    sub = ap.add_subparsers(dest="op")
    for op in ("compare", "hourly", "hint", "publish", "check"):
        p = sub.add_parser(op)
        p.add_argument("file", type=Path)
        if op == "compare":
            p.add_argument("--cap", type=int, required=True)
            p.add_argument("--minimum", type=int, required=True)
        if op in ("publish", "check"):
            p.add_argument("--format", choices=("html", "json"), required=True)
        if op == "publish":
            p.add_argument("--terms", type=Path, required=True)
        if op == "check":
            for option in ("watch", "receipts", "cart"):
                p.add_argument("--" + option, type=Path, required=True)
            p.add_argument("--replay-ms", type=int, required=True)
            p.add_argument("--hint", type=int)
            p.add_argument("--limit", type=int, choices=(4, 5, 6))
    args = ap.parse_args()
    try:
        if args.self_test and not args.op:
            result = demo()
        elif args.self_test or not args.op:
            ap.error("Choose one action.")
        elif args.op == "compare":
            result = compare(fetch(args.file), args.cap, args.minimum)
        elif args.op == "hourly":
            result = {"hourlyBounds": hourly(fetch(args.file, 16384))}
        elif args.op == "hint":
            result = {"hint": dates.suggest(model.read_days(fetch(args.file))[:-1])}
        elif args.op == "publish":
            sys.stdout.buffer.write(
                publish(fetch(args.file), fetch(args.terms), args.format)
            )
            return
        else:
            result = check(
                fetch(args.file),
                args.format,
                fetch(args.watch),
                fetch(args.receipts),
                fetch(args.cart),
                args.replay_ms,
                hint=args.hint,
                limit=args.limit,
            )
    except (OSError, ValueError, RecursionError):
        ap.error("Check format, scope, amount, time and revision.")
    print(json.dumps(result))


if __name__ == "__main__":
    main()

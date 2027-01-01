"""OfferWatch Resume. Local seller and watch commands. No external delivery."""

import re
import sqlite3
import sys
import tempfile
from pathlib import Path

from . import lantern_latch_pulse_gap_window_resume as w

csv, p = w.csv, w.p
HELP = """demo
recheck-screens
recheck-fit catalog.csv applied.csv private.csv screens.csv
recheck-demo
recheck-notice SERIES EPOCH_MS catalog.csv applied.csv WIDTH SCOPE AT_MS FIRM_MS SALE_MS
recheck-remember DB EXPECTED_SHA256 offline|online < notice.json
recheck-request DB RETURNED_MS allow|deny primary|backup|both|none
pair-demo
pair-example
pair-fit windows.csv
pair-release catalog.csv applied.csv WIDTH AFTER_MS THROUGH_MS
enroll DB SERIES EPOCH_MS catalog.csv private.csv WIDTH
publish SERIES EPOCH_MS catalog.csv applied.csv WIDTH SCOPE AT_MS FIRM_MS SALE_MS
receive DB EXPECTED_SHA256 < snapshot.json
status DB
withdraw DB
Public times are Unix milliseconds. Only CSV times are relative to EPOCH_MS.
The host independently authenticates the latest pin. No command sends a notification."""


def stamp(text):
    w.need(re.fullmatch("[1-9][0-9]{0,14}", text))
    return w.instant(int(text))


def example():
    return {
        "catalog.csv": (csv.CAT + "\nBOOK,98000,102000\nPEN,98000,102000\n").encode(),
        "applied.csv": (
            csv.CHANGES + "\nBOOK,1,0,99000,1\nPEN,1,0,102000,1\n"
            "BOOK,2,1000,102000,1\nBOOK,3,2000,99000,1\n"
        ).encode(),
        "private.csv": (csv.WATCH + "\nBOOK,100000,\n").encode(),
    }


def demo(*, paired=False):
    from unittest.mock import patch

    files = example()
    items = csv.catalog(files["catalog.csv"])
    epoch = 1800000000000
    at = epoch + 3000
    records = []

    def record(cards, cutoff):
        records.extend(cards)
        return True

    def permit():
        return True

    with tempfile.TemporaryDirectory() as tmp, patch.object(p.f, "now") as now:
        db = Path(tmp).resolve() / "watch.db"
        now.return_value = epoch + 100
        w.enroll(db, "shop", epoch, items, files["private.csv"], 5)
        raw = w.snapshot(
            "shop", epoch, items, files["applied.csv"], 5, 0, at, at + 5000, at + 12000
        )
        now.return_value = at + 100
        w.receive(db, raw, p.digest(p.parse(raw)))
        entry = w.status(db)["pending"]["origin"]
        quote = {
            "at": at + 10,
            "end": at + 50,
            "sku": "BOOK",
            "stock": True,
            "unit": 95000,
            "fee": 4000,
            "total": 99000,
            "quantity": 1,
            "currency": "KRW",
            "until": at + 5000,
        }
        if paired:
            from . import lantern_latch_pulse_gap_window_pair as pair

            pin = p.digest(p.parse(raw))

            def submit(route, cards, cutoff):
                return record(cards, cutoff)

            trials = [
                pair.deliver(
                    db,
                    quote,
                    pin=pin,
                    allowed=lambda token: token == pin,
                    ready=online.__contains__,
                    emit=submit,
                )
                for online in ((), ("backup",), ("primary",))
            ]
            return {
                "mode": "simulation",
                "entry_ms": entry - epoch,
                "statuses": [trial["status"] for trial in trials],
                "routes": [trial["route"] for trial in trials],
                "local_records": len(records),
                "end": w.withdraw(db)["status"],
                "sent": False,
            }
        first = w.deliver(db, quote, record, allowed=permit)["status"]
        again = w.deliver(db, quote, record, allowed=permit)["status"]
        ended = w.withdraw(db)["status"]
        return {
            "mode": "simulation",
            "entry_ms": entry - epoch,
            "first": first,
            "retry": again,
            "local_records": len(records),
            "end": ended,
            "sent": False,
        }


def recheck_demo():
    """Expire the original guarantee and deliver only against a renewed cart."""
    from unittest.mock import patch

    from . import lantern_latch_pulse_gap_window_recheck as refresh

    files = example()
    items = csv.catalog(files["catalog.csv"])
    epoch = 1800000000000
    event, sale = epoch + 2000, epoch + 16000
    seller = ("shop", epoch, items, files["applied.csv"], 5, 0)
    raw = refresh.notice(*seller, event, event + 5000, sale)
    observed = p.digest(p.parse(raw))
    records = []

    def emit(role, cards, cutoff):
        records.append((role, cards, cutoff))
        return True

    with tempfile.TemporaryDirectory() as tmp, patch.object(p.f, "now") as now:
        db = Path(tmp).resolve() / "watch.db"
        now.return_value = epoch + 100
        w.enroll(db, "shop", epoch, items, files["private.csv"], 5)
        now.return_value = event + 100
        marker = refresh.remember(db, raw, observed, unavailable=True)
        back = event + 5010
        now.return_value = back

        def ask():
            return refresh.request(
                db, back, allowed=lambda: True, ready=lambda role: role == "backup"
            )

        ticket = ask()
        repeat = ask()
        w.need(ticket["status"] == "refresh" and repeat["status"] == "consumed")
        at = back + 100
        new = w.snapshot(*seller, at, at + 5000, sale)
        pin = p.digest(p.parse(new))
        now.return_value = at + 100
        w.receive(db, new, pin)
        cart = {
            "at": at + 10,
            "end": at + 50,
            "sku": "BOOK",
            "stock": True,
            "unit": 95000,
            "fee": 4000,
            "total": 99000,
            "quantity": 1,
            "currency": "KRW",
            "until": at + 5000,
        }

        def deliver(name):
            return refresh.deliver(
                db,
                ticket,
                cart,
                pin=pin,
                allowed=lambda key: key == pin,
                ready=lambda role: role == name,
                emit=emit,
            )

        first = deliver("backup")
        retry = deliver("primary")
        return {
            "mode": "simulation",
            "marker": marker["status"],
            "after_firm_ms": back - event - 5000,
            "requests": [ticket["status"], repeat["status"]],
            "route": first["route"],
            "statuses": [first["status"], retry["status"]],
            "local_records": len(records),
            "end": w.withdraw(db)["status"],
            "sent": False,
        }


def recheck_args(cmd, rest):
    from . import lantern_latch_pulse_gap_window_recheck as refresh

    if cmd in ("recheck-screens", "recheck-fit"):
        from . import lantern_latch_pulse_gap_window_recheck_fit as fit

        if cmd == "recheck-screens":
            w.need(not rest)
            return fit.EXAMPLE
        catalog, prices, private, screens = rest
        return fit.audit(
            csv.catalog(csv.read(catalog)),
            csv.read(prices),
            csv.read(private),
            csv.read(screens),
        )
    if cmd == "recheck-demo":
        w.need(not rest)
        return recheck_demo()
    if cmd == "recheck-notice":
        series, epoch, catalog, prices, width, scope, at, firm, sale = rest
        return refresh.notice(
            series,
            stamp(epoch),
            csv.catalog(csv.read(catalog)),
            csv.read(prices),
            csv.decimal(width),
            csv.decimal(scope, 0),
            stamp(at),
            stamp(firm),
            stamp(sale),
        )
    if cmd == "recheck-remember":
        db, expected, mode = rest
        w.need(mode in ("offline", "online"))
        return refresh.remember(
            db,
            sys.stdin.buffer.read(p.LIMIT + 1),
            expected,
            unavailable=mode == "offline",
        )
    w.need(cmd == "recheck-request")
    db, returned, permission, screen = rest
    w.need(
        permission in ("allow", "deny")
        and screen in ("primary", "backup", "both", "none")
    )
    return refresh.request(
        db,
        stamp(returned),
        allowed=lambda: permission == "allow",
        ready=lambda role: screen in ("both", role),
    )


def run(args):
    if args == ["demo"]:
        return demo()
    if args == ["pair-demo"]:
        return demo(paired=True)
    cmd, *rest = args
    if cmd.startswith("recheck-"):
        return recheck_args(cmd, rest)
    if cmd in ("pair-example", "pair-fit", "pair-release"):
        from . import lantern_latch_pulse_gap_window_pair_audit as audit

        if cmd == "pair-example":
            w.need(not rest)
            return audit.EXAMPLE
        if cmd == "pair-release":
            catalog, applied, width, after, through = rest
            return audit.release(
                csv.catalog(csv.read(catalog)),
                csv.read(applied),
                csv.decimal(width),
                csv.decimal(after, 0),
                csv.decimal(through, 0),
            )
        (filename,) = rest
        return audit.audit(csv.read(filename))
    if cmd == "publish":
        series, epoch, catalog, prices, width, scope, at, firm, sale = rest
        return w.snapshot(
            series,
            stamp(epoch),
            csv.catalog(csv.read(catalog)),
            csv.read(prices),
            csv.decimal(width),
            csv.decimal(scope, 0),
            stamp(at),
            stamp(firm),
            stamp(sale),
        )
    db, *params = rest
    if cmd == "enroll":
        series, epoch, catalog, watch, width = params
        return w.enroll(
            db,
            series,
            stamp(epoch),
            csv.catalog(csv.read(catalog)),
            csv.read(watch),
            csv.decimal(width),
        )
    if cmd == "receive":
        (expected,) = params
        return w.receive(db, sys.stdin.buffer.read(p.LIMIT + 1), expected)
    w.need(not params and cmd in ("status", "withdraw"))
    return w.status(db) if cmd == "status" else w.withdraw(db)


def main():
    if sys.argv[1:] == ["--help"]:
        print(HELP)
        return
    try:
        result = run(sys.argv[1:])
        sys.stdout.buffer.write(result if type(result) is bytes else csv.dump(result))
    except (
        ValueError,
        TypeError,
        OverflowError,
        RecursionError,
        OSError,
        KeyError,
        sqlite3.Error,
    ):
        print('{"status":"hold","sent":false}', file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()

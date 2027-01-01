"""Exercise one permitted coupon across separate PHP processes in a temporary shop."""

import argparse
import importlib.util
import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from tools import mqtt_watch as wire

from . import perk_store, runtime
from .basket_store import insert

OUT = runtime.ROOT / "results/mqtt-origin.json"

# Names, source change, observer mode, acknowledge latest revision.
PLAN = [
    ("first", "approve", "on", True),
    ("steady", "noop", "on", True),
    ("on_lost", "add", "exit", False),
    ("off_lost", "remove", "off", True),
    ("roundtrip", "cycle", "off", True),
    ("on", "add", "on", True),
    ("unchanged", "noop", "on", True),
    ("description", "note", "on", True),
    ("unrelated", "personal", "on", True),
    ("private", "limit", "exit", True),
    ("public_again", "open", "on", True),
    ("allow", "approve", "on", True),
    ("cancel", "pause", "exit", True),
    ("restore", "restore", "off", True),
    ("allow_again", "approve", "on", True),
    ("permission", "revoke", "off", True),
    ("allow_last", "approve", "on", True),
    ("delete", "delete", "exit", True),
    ("replacement", "replace", "on", True),
    ("last", "noop", "on", True),
]


@contextmanager
def lab():
    # Template copies are private to this fixture. Reuse the same guarded perk_store.lab.
    spec = importlib.util.spec_from_file_location(
        "optional.woo._origin", perk_store.__file__
    )
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-origin-", dir="/tmp") as tmp:
        dest = Path(tmp)
        for name in (
            "fixture",
            "patch",
            "rest",
            "perk_store",
            "terms_signal",
            "mqtt_origin",
            "resend_source",
        ):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        base = (runtime.HERE / "bootstrap.php").read_text()
        path = json.dumps(str(dest / "mqtt_origin.php"))
        (dest / "bootstrap.php").write_text(
            insert(
                base,
                "if ($role==='rest') {",
                f"""if ($role==='origin') {{
    require {path};
    ow_reply(mo_main($input));
}}
""",
            )
        )
        private.runtime = SimpleNamespace(HERE=dest, __file__=runtime.__file__)
        with private.lab() as ask:
            yield ask


def run():
    rows = []
    board = wire.Board(["LAMP"])
    previous = None
    with lab() as ask:

        def call(op, **extra):
            return ask("origin", op=op, **extra)

        lamp = ask("seed", items=[{"sku": "LAMP", "price": 110000}])["ids"]["LAMP"]
        call("prepare")
        for name, op, mode, finish in PLAN:
            change = call(op, mode=mode)
            check = call("check")
            waiting = call("pending")["notice"]
            scan = call("scan")
            item = call("pending")["notice"]
            cart = ask("rest", id=lamp, coupon="save10")
            cart = {k: cart[k] for k in ("status", "total", "shipping")}
            ack = None
            if item is not None:
                body = wire.encode(item)
                if not board.accept("LAMP", body) or board.accept("LAMP", body):
                    raise ValueError("Unexpected duplicate")
                if previous and (
                    board.accept("LAMP", wire.encode(previous))
                    or call("ack", rev=previous["rev"])["accepted"]
                ):
                    raise ValueError("Old notice cleared new state")
                if call("pending")["notice"] != item:
                    raise ValueError("Missing pending item")
                previous = item
                if finish:
                    ack = call("ack", rev=item["rev"])["accepted"]
                    if not ack or call("pending")["notice"] is not None:
                        raise ValueError("Unconfirmed")
            data = dict(
                name=name,
                **change,
                check=check,
                waiting=waiting,
                scan=scan,
                item=item,
                cart=cart,
                ack=ack,
            )
            print(name, change, check, scan, item, cart, flush=True)
            rows.append(data)
        return {
            "rows": rows,
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
        }


def require(value):
    if not value:
        raise ValueError("Unexpected synthetic coupon evidence")


def audit(data):
    """Replay eligibility and the separate stale-retry control from the saved evidence."""
    require(
        set(data) == {"orders", "versions", "rows"}
        and type(data["orders"]) is int
        and data["orders"] == 0
    )
    require(
        data["versions"]
        == {
            "php": "8.5.4",
            "wordpress": "7.2",
            "woocommerce": "11.4.1",
            "db_schema": "11.4.1",
            "database": "11.8.6",
            "timezone": "UTC",
        }
    )
    observed = data["rows"]
    require(len(observed) == len(PLAN))
    # Expected change (None = no revision), cart total, dirty flag, two SQL counts.
    cases = {
        "first": (110000, 110000, True, 17, 13),
        "steady": (None, 110000, False, 2, 13),
        "on_lost": (95000, 95000, False, 2, 15),
        "off_lost": (110000, 110000, False, 2, 15),
        "roundtrip": (None, 110000, False, 2, 13),
        "on": (95000, 95000, True, 17, 13),
        "unchanged": (None, 95000, False, 2, 13),
        "description": (None, 95000, True, 16, 13),
        "unrelated": (None, 95000, False, 2, 13),
        "private": (0, 95000, False, 2, 17),
        "public_again": (None, 95000, True, 7, 4),
        "allow": (95000, 95000, True, 17, 13),
        "cancel": (0, None, False, 2, 9),
        "restore": (None, 95000, False, 2, 4),
        "allow_again": (95000, 95000, True, 17, 13),
        "permission": (0, 95000, False, 2, 7),
        "allow_last": (95000, 95000, True, 17, 13),
        "delete": (0, None, False, 2, 9),
        "replacement": (None, 105000, False, 2, 4),
        "last": (None, 105000, False, 2, 4),
    }
    now = 1800000000
    rev = 0
    pending = None
    previous = None
    processed = wire.Board(["LAMP"])
    repaired = []
    live = 0
    for (name, op, mode, finish), row in zip(PLAN, observed, strict=True):
        amount, total, hint, check_cost, scan_cost = cases[name]
        require(
            set(row)
            == {
                "name",
                "events",
                "stopped",
                "check",
                "scan",
                "item",
                "cart",
                "ack",
                "waiting",
            }
        )
        require(row["name"] == name and row["stopped"] is (mode == "exit"))
        hook = None
        if mode != "off":
            if op in ("add", "note", "personal", "limit", "open", "pause"):
                hook = "update_coupon"
            elif op == "delete":
                hook = "delete_coupon"
            elif op == "replace":
                hook = "new_coupon"
        require(row["events"] == ([hook] if hook else []))
        item = row["item"]
        if amount is not None:
            rev += 1
            expected = wire.notice(rev, amount, 2053900800)
            require(wire.encode(item) == wire.encode(expected))
            require(processed.accept("LAMP", wire.encode(item)))
            require(not processed.accept("LAMP", wire.encode(item)))
            if previous:
                require(not processed.accept("LAMP", wire.encode(previous)))
            previous = item
            live += int(amount > 0)
            if not hint:
                repaired.append(name)
        else:
            require(item is None)
        wait = item if hint else pending
        require(
            (row["waiting"] is None and wait is None)
            or (wait is not None and wire.encode(row["waiting"]) == wire.encode(wait))
        )
        require(row["ack"] is (True if item and finish else None))
        need = rev - int(amount is not None and not hint)
        for stage, dirty, number, queued, sql in [
            ("check", hint, need, wait, check_cost),
            ("scan", False, rev, item, scan_cost),
        ]:
            expected = {
                "hint": dirty,
                "rev": number,
                "pending": queued is not None,
                "queries": sql,
                "startup": 42,
            }
            require(
                json.dumps(row[stage], sort_keys=True)
                == json.dumps(expected, sort_keys=True)
            )
        pending = None if finish else item
        shipping = None if total is None else 0 if total == 95000 else 15000
        require(
            row["cart"]
            == {
                "status": "ready" if total else "coupon_rejected",
                "total": total,
                "shipping": shipping,
            }
        )
        if amount:
            require(total == amount)
        require(
            processed.candidate("LAMP", 100000, now) == (previous["amount"] == 95000)
        )
    # Post-hoc. A cold consumer has no higher revision to reject a stale queued item.
    stale = observed[3]
    cold = wire.Board(["LAMP"])
    require(
        cold.accept("LAMP", wire.encode(stale["waiting"]))
        and cold.candidate("LAMP", 100000, now)
    )
    require(
        cold.accept("LAMP", wire.encode(stale["item"]))
        and not cold.candidate("LAMP", 100000, now)
    )
    require(not cold.accept("LAMP", wire.encode(stale["waiting"])))
    return {
        "steps": len(observed),
        "repaired": repaired,
        "live": live,
        "withdrawn": rev - live,
        "duplicates_rejected": rev,
        "stale_rejected": rev - 1,
        "scan_sql": sum(row["scan"]["queries"] for row in observed),
    }


def interval_model(seconds, lifetime):
    """One missed hook, one contiguous window; enumerate integer-second phase offsets."""
    require(type(seconds) is int and 0 < seconds <= 86400 and 86400 % seconds == 0)
    require(type(lifetime) is int and lifetime > 0)
    scans = 86400 // seconds
    return {
        "phases": seconds,
        "detected": sum(delay < lifetime for delay in range(seconds)),
        "scans": scans,
        "query_budget": scans * 13,
        "with_boot": scans * (13 + 42),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--measure", action="store_true")
    group.add_argument("--verify", action="store_true")
    group.add_argument("--offline", action="store_true")
    args = cli.parse_args()
    data = json.loads(OUT.read_bytes()) if args.offline else run()
    print(json.dumps(audit(data), sort_keys=True))
    if args.offline:
        for seconds in (60, 300, 900):
            print(seconds, interval_model(seconds, 30))
    if args.measure:
        with OUT.open("x") as file:
            file.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
    if (
        args.verify
        and OUT.read_text() != json.dumps(data, indent=2, sort_keys=True) + "\n"
    ):
        raise ValueError("Reproduction differs")


if __name__ == "__main__":
    main()

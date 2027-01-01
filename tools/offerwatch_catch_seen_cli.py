"""Exercise display outcomes locally. No real carts, notification calls or persistent files."""

import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import offerwatch_catch_echo as echo
from tools import offerwatch_catch_echo_cli as original
from tools import offerwatch_catch_echo_scan as scan
from tools import offerwatch_catch_fare_cli as fixtures
from tools import offerwatch_catch_seen as seen
from tools import offerwatch_catch_seen_start as starts

w, need = echo.w, echo.need


def demo():
    sample, _ = fixtures._sample(96000, 96000, known=True)
    ids, rows = sample["approved"], sample["products"]
    names = sorted(ids)
    # The first three expire sooner. They also happen to have rendered correctly.
    for row in rows:
        if row["sku"] in names[:3]:
            row["extensions"]["offerwatch_notice"]["end"] = 15
            sample["entries"][row["sku"]]["verified"]["announced_end_ms"] = 15000

    now = 1000
    base = {"store": "lab", "scope": "test", "clock": lambda: now}
    ok = base | {"consent": True, "origin_current": True, "kr_single": True}

    def fetch(path, headers, _deadline):
        for row in rows:
            row["extensions"]["offerwatch_echo"] = {"check": headers[echo.HEADER]}
        return echo.Response(
            "lab", path, 200, "private, no-store", None, w.encode(rows).encode()
        )

    def current():
        read = echo.read(
            store="lab",
            approved=ids,
            fetch=fetch,
            consent=lambda: True,
            clock=base["clock"],
            until_ms=30000,
        )
        need(read is not None)
        return read

    with TemporaryDirectory() as root:
        path = Path(root) / "demo.db"
        seen.open_watch(
            path,
            **base,
            approved=ids,
            watches=names,
            cap=100000,
            until_ms=30000,
            budget=8,
            consent=True,
            kr_single=True,
            retry_missed=True,
        )
        visits = []
        confirmed = 0
        for i, start in enumerate((2000, 7000)):
            now = start
            read = current()
            now = start + 20
            claim = seen.claim(path, read, **ok, limit=2 if i else 6)
            ticket = claim["ticket"]
            need(ticket and len(claim["check"]) == (2 if i else 6))
            if i:
                baseline = scan.rebuild(
                    read,
                    store="lab",
                    origin_current=True,
                    now_ms=now,
                    watches=names,
                    previous=names,
                    cap=100000,
                    limit=2,
                    consent=True,
                    kr_single=True,
                )
            now = start + 40  # Simulated cart work begins after claim returns.
            entries = {}
            for sku in claim["check"]:
                entry = sample["entries"][sku]
                entry["bill"]["checked_ms"] = now + 60
                entries[sku] = entry
            now = start + 140
            after = current()
            now = start + 160
            decisions = seen.arm(path, after, **ok, ticket=ticket, entries=entries)
            need(decisions.keys() == entries.keys())
            now = start + 180
            outcomes = {}
            for sku in claim["check"]:
                decision = decisions[sku]
                need(decision["status"] == "matched")
                need(seen.guard(path, **base, ticket=ticket, sku=sku, consent=True))
                if not i and sku == names[-1]:
                    continue  # Lost outcome. No automatic retry.
                if not i and sku in names[3:5]:
                    outcomes[sku] = {
                        "status": "missed",
                        "withdrawn": True,
                        "cleared_ms": start + 3400,
                    }
                else:
                    outcomes[sku] = {
                        "status": "visible",
                        "total": decision["total"],
                        "first_ms": start + 200,
                        "last_ms": start + 3300,
                        "clear_ms": start + 3400,
                    }
            now = start + 3450
            summary = seen.finish(
                path, **base, consent=True, ticket=ticket, outcomes=outcomes
            )
            now += 1
            need(summary == seen.status(path, **base) and not summary["pending"])
            visits.append(
                {
                    "check": claim["check"],
                    "visible": summary["visible"] - confirmed,
                    "missed": sum(v["status"] == "missed" for v in outcomes.values()),
                    "unknown": len(decisions) - len(outcomes),
                    "remaining": claim["remaining"],
                }
            )
            confirmed = summary["visible"]
        now += 10
        need(seen.cancel(path, **base)["status"] == "cancelled")
        return {
            "simulation": True,
            "sent": 0,
            "orders": 0,
            "first": visits[0],
            "without_history": baseline["check"],
            "second": visits[1],
            "summary": summary,
        }


def after_example():
    data = original.example()
    data.pop("previous")
    data["registered_ms"] = {n: 1 for n in data.pop("watches")}
    data["registered_ms"]["WX-1"] = data["now_ms"]
    data["confirmed"] = []
    return data


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in (
        "seen-demo",
        "seen-start",
        "seen-example",
    ):
        return original.main()
    try:
        need(len(sys.argv) == 2)
        if sys.argv[1] == "seen-start":
            source = original.inputs
            result = starts.plan(**source.read(sys.stdin.buffer.read(source.LIMIT + 1)))
        elif sys.argv[1] == "seen-example":
            result = after_example()
        else:
            result = demo()
        print(w.encode(result))
        return 0
    except (
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
        RecursionError,
        OSError,
        sqlite3.Error,
    ):
        print(w.encode({"status": "hold"}))
        return 2

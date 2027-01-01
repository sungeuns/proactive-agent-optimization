"""Isolated ReturnWatch tour with known merchant samples and simulated receipts."""

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from tools import offerwatch_renew_delivery as delivery

calendar, echo, w, need = delivery.calendar, delivery.echo, delivery.w, delivery.need
ROOT = Path(__file__).resolve().parents[1]
PROFILES = ("brief", "shift")
APPROVED = {"BAG": 101, "BOX": 102, "CUP": 103, "PEN": 104}
START = 1767225600000
T = START + 10 * calendar.DAY
END = T + 40000
STORE = "sample"
OWNER = {"store": STORE, "scope": "local-demo"}
STEPS = ("first", "repeat", "return", "date_edit")
MAX_BYTES = 4096
PAGES = {"guide": "pilot/renew-delivery.ko.md", "page": "docs/renew-calendar.ko.html"}


def asset(name):
    if ROOT.is_dir():
        return (ROOT / name).read_bytes()
    with zipfile.ZipFile(ROOT) as archive:
        return archive.read(name)


def source(profile):
    need(profile in PROFILES)
    return asset(f"examples/renew-calendar/{profile}.csv")


def fixture(raw):
    """Byte comparison precedes any parsing, ledger creation or checkout simulation."""
    for name in PROFILES:
        csv = source(name)
        if calendar.pack(csv) == raw:
            return name, csv
    raise ValueError("Expected an unchanged sample.")


def normal(profile, sku):
    return 110000 if profile == "shift" and sku == "CUP" else 120000


def edition(profile, history, at):
    """Extend both catalogs identically across private watches."""
    extra = []
    if at >= T + 10000:
        for sku in APPROVED:
            price = normal(profile, sku)
            extra.append(f"{sku},{T + 8000},{T + 8100},{price},{price}")
    for sku in APPROVED:
        extra.append(f"{sku},{at},{at + 100},{normal(profile, sku)},95000")
    return calendar.pack(
        history.rstrip(b"\r\n") + b"\n" + "\n".join(extra).encode("ascii")
    )


def snapshot(profile, at, phase):
    """Independent mock Store API response. No product parameters come from stdin."""
    tick = at
    start = T + (9000 if phase == "date_edit" else -2000)

    def fetch(path, headers, _until):
        nonlocal tick
        rows = []
        for sku, identifier in APPROVED.items():
            rows.append(
                {
                    "sku": sku,
                    "id": identifier,
                    "type": "simple",
                    "is_in_stock": True,
                    "is_purchasable": True,
                    "is_password_protected": False,
                    "on_sale": True,
                    "prices": {
                        "regular_price": str(normal(profile, sku)),
                        "price": "95000",
                        "sale_price": "95000",
                        "currency_code": "KRW",
                        "currency_minor_unit": 0,
                    },
                    "extensions": {
                        "offerwatch_notice": {
                            "start": start // 1000,
                            "end": END // 1000,
                        },
                        "offerwatch_echo": {"check": headers[echo.HEADER]},
                        "offerwatch_fare": {"kr_guest": 4000},
                    },
                }
            )
        tick += 100
        return echo.Response(
            STORE, path, 200, "private, no-store", None, w.encode(rows).encode()
        )

    result = echo.read(
        store=STORE,
        approved=APPROVED,
        fetch=fetch,
        consent=lambda: True,
        until_ms=END,
        clock=lambda: tick,
    )
    need(result is not None)
    return result


def entry(sku, at):
    return {
        "bill": {
            "sku": sku,
            "unit": 95000,
            "fee": 4000,
            "qty": 1,
            "total": 99000,
            "stock": True,
            "on_sale": True,
            "checked_ms": at + 200,
        },
        "verified": {
            "sku": sku,
            "total": 99000,
            "status": "verified",
            "announced_end_ms": None,
            "until_ms": at + 6000,
        },
        "guard": {"status": "current", "until_ms": at + 6000},
    }


def visit(path, index, raw):
    """Reopen the private ledger once. The child sees no private SKU on its command line."""
    name, history = fixture(raw)
    phase = STEPS[index]
    at = T + index * 5000
    offset = index * 5000
    first = snapshot(name, at, phase)
    packet = raw if index == 0 else edition(name, history, at)
    options = OWNER | {"consent": True, "origin_current": True, "kr_single": True}
    choice = delivery.claim(
        path, first, packet, clock=lambda: at + 110, limit=1, **options
    )
    step = {
        "phase": phase,
        "at_ms": offset,
        "check": choice["check"],
        "simulated_receipt": None,
    }
    if not choice["check"]:
        need(choice["ticket"] is None)
        return step
    (sku,) = choice["check"]
    ticket = choice["ticket"]
    cart = entry(sku, at)
    latest = snapshot(name, at + 300, phase)
    next_packet = edition(name, history, at + 300)
    result = delivery.arm(
        path,
        first,
        packet,
        latest,
        next_packet,
        ticket=ticket,
        entries={sku: cart},
        clock=lambda: at + 410,
        **options,
    )
    need(result[sku]["status"] == "matched" and result[sku]["total"] == 99000)
    valid = OWNER | {"ticket": ticket, "consent": True}
    need(delivery.once(path, sku=sku, clock=lambda: at + 450, **valid))
    receipt = {
        "first_ms": at + 500,
        "last_ms": at + 3600,
        "clear_ms": at + 3700,
        "total": 99000,
    }
    summary = delivery.finish(
        path, receipts={sku: receipt}, clock=lambda: at + 3750, **valid
    )
    need(not summary["pending"] and not summary["blocked"])
    step["simulated_receipt"] = receipt
    return step


CHILD = """
import os
import sys
sys.path.insert(0, sys.argv[1])
from tools.offerwatch_renew_demo import visit, MAX_BYTES, w
row=visit('demo.sqlite', int(sys.argv[2]), sys.stdin.buffer.read(MAX_BYTES+1))
print(w.encode([os.getpid(),row]))
"""


def replay(raw, watch):
    """Explicit named demo watch. Only a known public fixture can enter this simulation."""
    need(watch in APPROVED)
    profile, _ = fixture(raw)
    steps = []
    with tempfile.TemporaryDirectory(prefix="returnwatch-") as folder:
        path = Path(folder) / "demo.sqlite"
        private = {
            watch: {"registered_ms": START, "last_shown_ms": None, "cap": 100000}
        }
        delivery.open_watch(
            path,
            approved=APPROVED,
            watches=private,
            until_ms=END,
            consent=True,
            kr_single=True,
            clock=lambda: START,
            **OWNER,
        )
        for index, phase in enumerate(STEPS):
            completed = subprocess.run(
                [sys.executable, "-I", "-S", "-B", "-c", CHILD, str(ROOT), str(index)],
                cwd=folder,
                input=raw,
                capture_output=True,
                check=True,
                timeout=15,
            )
            pid, step = w.read(completed.stdout)
            need(pid != os.getpid() and step["phase"] == phase)
            need(step["check"] in ([], [watch]))
            steps.append(step)
        summary = delivery.status(path, clock=lambda: T + 20000, **OWNER)
        need(summary == {"pending": False, "confirmed": 1, "blocked": 0})
        delivery.cancel(path, **OWNER)
    return {
        "simulation": True,
        "sample": profile,
        "watch": watch,
        "processes": len(steps),
        "steps": steps,
        "sequence": [int(s["simulated_receipt"] is not None) for s in steps],
        "sent": 0,
        "orders": 0,
    }


def main():
    args = sys.argv[1:]
    try:
        if args == ["demo"]:
            result = replay(calendar.pack(source("shift")), "PEN")
        elif len(args) == 1 and args[0] in PAGES:
            sys.stdout.buffer.write(asset(PAGES[args[0]]))
            return 0
        elif len(args) == 2 and args[0] == "example":
            sys.stdout.buffer.write(calendar.pack(source(args[1])))
            return 0
        else:
            need(len(args) == 3 and args[:2] == ["replay", "--watch"])
            result = replay(sys.stdin.buffer.read(MAX_BYTES + 1), args[2])
        print(w.encode(result))
        return 0
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        print(w.encode({"simulation": True, "status": "hold", "sent": 0, "orders": 0}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

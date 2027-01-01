"""Measure a real cart, a paired unprotected session and post-expiry cache behavior."""

import json
import socket
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstcover_native_live as live

runtime = live.runtime
ROOT = runtime.ROOT
RUNNER = live.HERE / "catch_renew_firstcover_native_run.sh"
PLAN = ROOT / "research/catch-renew-firstcover-native-plan.ko.md"
ZONES = ("UTC", "Asia/Seoul")
# name, first price, second price, threshold, flat rate, first item available.
SCENARIOS = (
    ("steady", 60000, 50000, 110000, 5000, True),
    ("raised", 60000, 50000, 110001, 5000, True),
    ("oneLess", 59999, 50000, 110000, 5000, True),
    ("bothLess", 59990, 48900, 110000, 5000, True),
    ("oneWonRate", 60000, 50000, 110001, 1, True),
    ("halfRate", 60000, 50000, 110001, 2500, True),
    ("overRate", 60000, 50000, 110001, 5001, True),
    ("offset", 60001, 49999, 110001, 5000, True),
    ("raisedPrice", 60001, 50000, 110002, 5000, True),
    ("zeroRate", 60000, 50000, 110001, 0, True),
    ("naturallyFree", 59500, 50000, 109000, 5000, True),
    ("out", 59999, 50000, 110000, 5000, False),
    ("back", 60000, 50000, 110001, 5000, True),
)
PRICES = [60000, 50000, 50000]


def need(cond):
    if not cond:
        raise ValueError("Unexpected cart coverage evidence")


def sources():
    files = [
        Path(__file__),
        RUNNER,
        PLAN,
        Path(live.__file__),
        live.HOOK,
        Path(live.previous.__file__),
        Path(live.previous.previous.__file__),
        live.HERE / "catch_renew_firstinbox_store.php",
        Path(runtime.__file__),
        live.HERE / "woo/bootstrap.php",
    ]
    return {
        str(p.resolve().relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in files
    }


def now():
    return time.time_ns() // 1000000


def script(zone):
    def base(label, prices=PRICES, fee=5000, stock=True):
        return (
            label,
            "commit",
            {"prices": prices, "stock": [stock, True, True], "fee": fee, "ttl": 180},
        )

    def rates(label, threshold, fee=5000):
        return label, "rates", {"threshold": threshold, "fee": fee}

    def prime(label, i, slots=None, **kw):
        return label, "basket", {"key": i, "slots": slots or [0, 1], **kw}

    def issue(label, i, **kw):
        return label, "cover", {"key": i, "ttl_ms": 60000, **kw}

    def view(label, i, **kw):
        return label, "covered", {"key": i, **kw}

    yield "seed", "seed", {"prices": PRICES}
    yield base("begin")
    for key in (0, 1):
        yield prime(f"pair{key}", key)
    yield issue("issue", 0)
    yield issue("repeat", 0)
    for name, p, q, threshold, fee, stock in SCENARIOS:
        yield base(name + "/products", [p, q, 50000], fee, stock)
        yield rates(name + "/rate", threshold, fee)
        for key in [0, 1] if zone == "UTC" else [1, 0]:
            yield view(f"{name}/{key}", key)
    yield base("reset")
    for key, slots in [
        (2, [0, 2]),
        (3, [0, 0, 1]),
        (4, [0, 1]),
        (5, [0, 1]),
        (6, [0, 1]),
    ]:
        yield prime(f"bad{key}", key, slots, coupon=key == 4)
        if key == 5:
            yield "move", "adjust", {"key": key, "postcode": "63122"}
        yield issue(f"denied{key}", key, **({"deadline_ms": 1} if key == 6 else {}))
    for key in range(7, 11):
        yield prime(f"start{key}", key)
        yield issue(f"attached{key}", key)
    yield rates("far", 500000)
    for key, change in enumerate(
        [{"postcode": "63122"}, {"qty": 2}, {"extra": 2}, {"coupon": True}], 7
    ):
        yield view(f"before{key}", key)
        yield f"edit{key}", "adjust", {"key": key, **change}
        yield view(f"after{key}", key)
    yield "return", "adjust", {"key": 7, "postcode": "04524"}
    yield view("resume", 7)
    yield base("window")
    for key in (11, 12):
        yield prime(f"window{key}", key)
    yield issue("deadline", 11, deadline_ms="soon")
    yield "short", "cover", {"key": 12, "ttl_ms": 3000}
    yield rates("raise", 110001)
    for key in (11, 12):
        yield view(f"valid{key}", key, keep_cache=key == 12)
        yield view(f"again{key}", key, keep_cache=key == 12)
    yield "elapsed", "wait", {}
    for key in (11, 12):
        yield view(f"expired{key}", key, keep_cache=key == 12)
        yield view(f"fresh{key}", key)
    yield rates("restore", 110000)
    for key in (11, 12):
        yield issue(f"noRenew{key}", key)
    yield "orders", "end", {}


def run(zone, ask):
    entries = []
    end = 0
    for label, op, args in script(zone):
        if op == "wait":
            time.sleep(max(0, end + 30 - now()) / 1000)
            continue
        if args.get("deadline_ms") == "soon":
            args["deadline_ms"] = now() + 3000
        start = now()
        result = ask("firstinbox", op=op, **args)
        entries.append([label, op, args, start, now(), result])
        if label in ("short", "deadline"):
            end = max(end, result["until_ms"])
    return {"version": ask("versions"), "entries": entries}


def shop(zone):
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        live.prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return run(zone, ask)


if __name__ == "__main__":
    data = {"sources": sources(), "stores": [shop(tz) for tz in ZONES]}
    need(sources() == data["sources"])
    print(json.dumps(data, indent=2))

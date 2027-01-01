"""Unannounced sales, two actual mail formats and independent guest carts on private displays."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.inbox_lab import PIN as SERVER_PIN
from optional.inbox_lab import lab
from optional.native_trials import now, publish
from pao.core import Agent, require
from pao.demo import offer
from tools.basket_choice import verify_quote

from .basket import TimedSession
from .inbox_transport import checkpoint
from .inbox_trial import enroll
from .mail_store import PIN, store
from .pool_trial import clock
from .receipt_trial import wait
from .runtime import ROOT
from .skill_trial import compact
from .surprise_mail import listen

OUT = ROOT / "results/surprise-woo.json"
PARTIAL = ROOT / "artifacts/surprise-progress.json"
KEYS = ("fixed", "dense", "once", "retry", "repeat", "text", "time", "blend")
# Price offset, suggested review offset, actual free-shipping offset and duration, worker delay.
# Counterbalance first mailbox, rotate through all 24 start/lag combinations.
GRID = tuple(
    ("grid", i % 6, 1 + (i // 6 + i % 6) % 4, 1 + (i // 6 + i % 6) % 4, 1, 190)
    for i in range(24)
)
EXTRA = (
    ("slip", 1, 2, 3, 1, 190),
    ("earlier", 4, 3, 2, 1, 190),
    ("late", 2, 1, 1, 1, 2150),
    ("long", 2, 1, 0, 5, 190),
    ("never", 3, 2, None, 0, 190),
    ("revoked", 0, 3, 3, 1, 190),
    ("delayed", 5, 4, 4, 1, 2150),
    ("held", 3, 3, 3, 1, None),
)
PLAN = GRID + EXTRA
CROSS = (0, 1, 2, 3, 12, 13, 14, 15)
CROSS_OUT = OUT.with_name("surprise-cross.json")


def due(key, slot, used, seen, review):
    """Only public clock, spent attempts and observations available by this tick."""
    if key == "dense":
        return True
    if key == "fixed":
        return slot in (4, 6)
    if key == "blend":
        if len(used) >= 2:
            return False
        if seen is None:
            return slot in (4, 6)
        return slot in (max(seen, review), max(seen, review) + 1)
    if seen is None:
        return False
    if key in ("text", "time"):
        return slot == max(seen, review)
    return slot - seen in {"once": (0,), "retry": (0, 2), "repeat": (0, 1, 2, 3)}[key]


def charge(ask, pid, zero):
    start = now() - zero
    q = ask("rest", id=pid, coupon="save10")
    end = now() - zero
    price = q["total"] - q["shipping"] + q["discount"]
    require(price in (100000, 150000))
    _, value = verify_quote(q, "UTC", price, 10000, "required")
    return {"start": start, "end": end, "total": value, "quote": q}


def lane(key, subscription, screen, phones, zero, merchant, pid, source):
    path, sid = subscription
    seen = review = None
    checks = []
    for tick in range(10):
        offset = 1000 * tick
        wait(zero, offset + 250)
        if source and seen is None and source.done():
            packet = source.result()
            if packet["read"] is not None:
                seen = tick
                if key in ("text", "time", "blend"):
                    review = packet["hint"] // 1000
        if not due(key, tick, checks, seen, review):
            continue
        agent = Agent(path, clock)
        if agent.watch(sid)["state"] != "active":
            break
        row = charge(merchant, pid, zero)
        checks.append(row)
        version = len(checks) + 1
        if row["end"] - offset >= 650:
            row.update(slot=tick, decision="slow", commit=None)
            continue
        result = agent.decide(
            sid,
            offer(
                version, total=row["total"], sku="UTC", until=zero // 1000 + tick + 1
            ),
            version,
            str(version),
        )
        row.update(slot=tick, decision=result, commit=now() - zero)
        if result == "recorded":
            require(row["total"] == 90000 and phones.sent[key] is None)
            if row["commit"] < offset + 650:
                phones.sent[key] = now() - zero
                screen.send("woo_exact", timeout=200)
            break
    return {
        "seen": seen,
        "checks": checks,
        "receipts": [[x["version"], x["total"]] for x in Agent(path, clock).receipts()],
    }


def trial(n, case, box, ask, pid, phones, folder, *, cross=False):
    name, first, hint, lag, length, delay = case
    typed = (n + n // 6 + int(cross)) % 2
    opening = first + lag if lag is not None else None
    closing = opening + length if opening is not None else None
    initial = ask("rest", id=pid, coupon="save10")
    require(verify_quote(initial, "UTC", 150000, 10000, "required") == ("use", 140000))
    require(ask("terms", before_coupon=lag == 0)["before_coupon"] == (lag == 0))
    subscriptions = enroll(folder, KEYS)
    anchors = [checkpoint(box, i) for i in (0, 1)]
    epoch = clock() + 3
    zero = epoch * 1000
    sale_start = epoch + first
    expiry = sale_start + 5
    require(
        ask("discovery", op="schedule", first=sale_start, end=expiry, price=100000)
        == {"alarm": sale_start, "end": expiry}
    )
    phones.start(epoch, KEYS, coverage_ms=10000)

    def sender():
        wait(zero, first * 1000 + 10)
        started = now() - zero
        begin = ask("inbox", op="activate")
        ready = now() - zero
        require(begin == {"started": [1, 1], "waiting": [2, 0]})
        if delay is None:
            return [started, ready, None]
        wait(zero, first * 1000 + delay)
        packet = ask(
            "inbox", op="dispatch", extra=typed, shipping_review=sale_start + hint
        )
        require(packet["tasks"] == [2, 2])
        return [
            started,
            ready,
            [{k: v - zero for k, v in info.items()} for info in packet["mail"]],
        ]

    def settings():
        revoked = None
        if name == "revoked":
            wait(zero, first * 1000 + 1050)
            for path, sid in subscriptions.values():
                Agent(path, clock).revoke(sid)
            revoked = now() - zero
        if lag is None:
            return None, None, revoked
        if lag:
            wait(zero, opening * 1000)
            require(ask("terms", before_coupon=True)["before_coupon"])
            released = now() - zero
        else:
            released = first * 1000
        wait(zero, closing * 1000)
        require(not ask("terms", before_coupon=False)["before_coupon"])
        return released, now() - zero, revoked

    def control():
        refs = []
        for t in range(first, first + 5):
            wait(zero, 1000 * t + 375)
            refs.append(charge(ask, pid, zero))
        return refs

    with ThreadPoolExecutor(15) as executor:
        send = executor.submit(sender)
        signals = {
            k: executor.submit(listen, box, idx, anchors[idx], idx == typed, zero)
            for k, idx in (("text", 1 - typed), ("time", typed))
        }
        terms = executor.submit(settings)
        verification = executor.submit(control)
        work = {
            k: executor.submit(
                lane,
                k,
                subscriptions[k],
                phones.screens[i],
                phones,
                zero,
                ask,
                pid,
                None
                if k in ("fixed", "dense")
                else signals["time" if k == "time" else "text"],
            )
            for i, k in enumerate(KEYS)
        }
        worker = send.result()
        readings = {k: v.result() for k, v in signals.items()}
        release, reset, revoked = terms.result()
        controls = verification.result()
        lanes = {k: v.result() for k, v in work.items()}
    for r in readings.values():
        require(r["hint"] == ((first + hint) * 1000 if delay is not None else None))
    require(
        [r["total"] for r in controls]
        == [
            90000 if lag is not None and lag <= x < lag + length else 105000
            for x in range(5)
        ]
    )
    wait(zero, 10050)
    after = ask("rest", id=pid, coupon="save10")
    require(after == initial)
    ask("discovery", op="cancel")
    final = ask("mail", op="step", price=None, terms=None, fire=False, send=True)
    require(final["price"] == 150000 and final["calls"] == [])
    valid = lag is not None and revoked is None
    screens = phones.finish(
        start=release if release is not None else first * 1000,
        end=(closing if closing is not None else first + 5) * 1000,
        eligible=valid,
    )
    require(ask("orders") == {"count": 0})
    return {
        "case": list(case),
        "n": n,
        "typed": typed,
        "initial": initial,
        "worker": worker,
        "readings": readings,
        "release": release,
        "reset": reset,
        "revoked": revoked,
        "controls": controls,
        "lanes": lanes,
        "screens": screens,
        "unknown": phones.errors,
        "restored": after,
        "orders": 0,
        "remaining": final["tasks"],
    }


def measure(smoke, cross=False):
    output = CROSS_OUT if cross else OUT
    progress = PARTIAL.with_name("surprise-cross-progress.json") if cross else PARTIAL
    require(smoke or not output.exists())
    report = (
        json.loads(progress.read_bytes())
        if progress.is_file() and not smoke
        else {"smtp": SERVER_PIN, "wpc": PIN, "rows": []}
    )
    rows = report["rows"]
    plan = (
        (0, len(GRID) - 1) if smoke else (CROSS if cross else tuple(range(len(PLAN))))
    )
    require(
        [(r["n"], r["case"]) for r in rows]
        == [(i, list(PLAN[i])) for i in plan[: len(rows)]]
    )
    with ExitStack() as stack, lab() as box, store(inbox=box) as (ask, pid):
        report["versions"] = ask("versions")
        phones = TimedSession(stack)
        step_start = len(rows)
        step = step_start % 8
        phones.screens = phones.screens[step:] + phones.screens[:step]
        for n in range(len(rows), len(plan)):
            if n != step_start:
                for i in (0, 1):
                    require(ask("mail", op="enrol", index=i)["success"] is True)
            with TemporaryDirectory() as root:
                index = plan[n]
                r = trial(
                    index, PLAN[index], box, ask, pid, phones, Path(root), cross=cross
                )
            rows.append(r)
            phones.screens.append(phones.screens.pop(0))
            if not smoke:
                publish(progress, compact(report))
            print(
                n,
                r["case"],
                r["release"],
                r["readings"],
                [k for k in KEYS if r["screens"][k]["score"]["confirmed"]],
                r["unknown"],
                flush=True,
            )
    if not smoke:
        with output.open("xb") as f:
            f.write(compact(report) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--measure", action="store_true")
    group.add_argument("--smoke", action="store_true")
    group.add_argument("--cross", action="store_true")
    flags = cli.parse_args()
    measure(flags.smoke, flags.cross)

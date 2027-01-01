"""Real local WooCommerce shipping edits to synthetic IMAP messages to virtual screens."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.adaptive_review import learn
from optional.inbox_lab import PIN as SERVER_PIN
from optional.inbox_lab import lab
from optional.native_trials import now, publish
from pao.core import Agent, require
from pao.demo import offer

from .basket import TimedSession
from .change_mail import read, send, worth_checking
from .inbox_transport import checkpoint
from .inbox_trial import enroll
from .mail_store import PIN, store
from .pool_trial import clock
from .receipt_trial import wait
from .runtime import ROOT
from .skill_trial import compact
from .surprise_trial import charge, due

OUT = ROOT / "results/change-woo.json"
PROGRESS = ROOT / "artifacts/change-progress.json"
TRAINED = learn()
KEYS = ("dense", "adaptive", "retry", "blend", "bell", "copy", "tag", "pair")
# Mode, first price tick, forecast delay, actual delay (None if no window), duration.
GRID = tuple(
    (mode, (2 * i + j // 2) % 6, hint, lag, 1)
    for i, (hint, lag) in enumerate(((3, 3), (4, 3), (2, 4), (3, 4)))
    for j, mode in enumerate(("quiet", "noise", "quiet", "noise"))
)
EXTRA = (
    ("no_price", 1, 2, 3, 1),
    ("late_price", 5, 4, 4, 1),
    ("no_change", 0, 3, 3, 1),
    ("no_change", 2, 2, 3, 1),
    ("late_change", 1, 2, 3, 1),
    ("late_change", 1, 2, 3, 2),
    ("reversed", 2, 2, 3, 1),
    ("no_both", 1, 3, 3, 1),
    ("duplicate", 2, 3, 4, 1),
    ("early", 0, 3, 1, 1),
    ("revoked", 1, 2, 4, 1),
    ("never", 3, 2, None, 0),
)
PLAN = GRID + EXTRA
OFFSET = 360
DEADLINE = 790


def decision(key, tick, checks, events):
    """Replayable decisions using only mail already parsed by the current deadline."""
    if key == "dense":
        return True
    if len(checks) >= 2:
        return False
    seen = review = latest = None
    for event in events:
        slot = max(0, (event["read"] - OFFSET + 999) // 1000)
        if slot > tick:
            continue
        if "hint" in event:
            seen, review = slot, event["hint"] // 1000
        elif latest is None or latest[1]["rev"] < event["change"]["rev"]:
            latest = slot, event["change"]
    if key in ("guard", "standby"):
        # Preserve the forecast and the retry, but accept an earlier
        # qualifying change. Only standby limits pre-mail polling to one.
        if latest is not None and latest[0] == tick and worth_checking(latest[1]):
            return True
        if key == "standby" and seen is None:
            return tick == 4 and not checks
        return due("blend", tick, checks, seen, review)
    if key == "adaptive":
        return TRAINED.due(
            tick, seen, review, [(q["slot"], q["total"]) for q in checks]
        )
    if key in ("retry", "blend"):
        return due(key, tick, checks, seen, review)
    if key == "pair" and seen is not None and tick == max(seen, review):
        return True
    return (
        latest is not None
        and latest[0] == tick
        and (key == "bell" or worth_checking(latest[1]))
    )


def lane(key, subscription, screen, phones, zero, ask, pid, events):
    path, sid = subscription
    checks = []
    for tick in range(10):
        t = 1000 * tick
        wait(zero, t + OFFSET)
        if not decision(key, tick, checks, events.copy()):
            continue
        agent = Agent(path, clock)
        if agent.watch(sid)["state"] != "active":
            break
        q = charge(ask, pid, zero)
        checks.append(q)
        version = 1 + len(checks)
        if q["end"] >= t + DEADLINE:
            q.update(slot=tick, decision="slow", commit=None)
            continue
        result = agent.decide(
            sid,
            offer(version, total=q["total"], sku="UTC", until=zero // 1000 + tick + 1),
            version,
            str(version),
        )
        q.update(slot=tick, decision=result, commit=now() - zero)
        if result == "recorded":
            require(q["total"] == 90000 and phones.sent[key] is None)
            if q["commit"] < t + DEADLINE:
                phones.sent[key] = now() - zero
                screen.send("woo_exact", timeout=120)
            break
    return {
        "checks": checks,
        "receipts": [[x["version"], x["total"]] for x in Agent(path, clock).receipts()],
    }


def changes(case):
    mode, first, _, lag, span = case
    plan = []
    if mode in ("noise", "duplicate", "revoked", "never"):
        plan.extend([(first + 1, "lower"), (first + 2, "both")])
    if lag is not None:
        plan.extend([(first + lag, "before"), (first + lag + span, "after")])
    return plan


def trial(n, box, ask, pid, phones, folder, case, keys):
    mode, first, hint, lag, span = case
    typed = (n + n // 2) % 2
    base = ask("terms", before_coupon=False)
    require(ask("shipping_change", op="open")["view"]["shipping"] == base)
    require(ask("shipping_change", op="caption")["event"] is None)
    subscriptions = enroll(folder, keys)
    anchors = [checkpoint(box, i) for i in (0, 1)]
    epoch = clock() + 3
    zero = epoch * 1000
    initial = charge(ask, pid, zero)
    require(initial["total"] == 140000)
    target = epoch + first
    require(
        ask("discovery", op="schedule", first=target, end=target + 5, price=100000)
        == {"alarm": target, "end": target + 5}
    )
    phones.start(epoch, keys, coverage_ms=10000)
    streams = [[], []]

    def price():
        wait(zero, first * 1000 + 10)
        status = ask("inbox", op="activate")
        require(status == {"started": [1, 1], "waiting": [2, 0]})
        ready = now() - zero
        if mode in ("no_price", "no_both"):
            return [ready, None]
        wait(zero, first * 1000 + (2150 if mode == "late_price" else 190))
        result = ask("inbox", op="dispatch", extra=typed, shipping_review=target + hint)
        require(result["tasks"] == [2, 2])
        return [
            ready,
            [{k: v - zero for k, v in msg.items()} for msg in result["mail"]],
        ]

    def dispatch(i, record, until):
        wait(zero, until)
        return send(box, i, typed == i, record, zero)

    def settings():
        log = []
        revoked = None
        if mode == "revoked":
            wait(zero, first * 1000 + 650)
            for path, sid in subscriptions.values():
                Agent(path, clock).revoke(sid)
            revoked = now() - zero
        for rev, (tick, op) in enumerate(changes(case), 1):
            wait(zero, tick * 1000)
            start = now() - zero
            row = ask("shipping_change", op=op)
            ready = now() - zero
            require(row["event"] == {"revision": rev, "refresh": ["shipping"]})
            rule = row["view"]["shipping"]
            record = {
                "rev": rev,
                "price": row["view"]["item"]["now"],
                "fee": rule["fee"],
                "minimum": rule["minimum"],
                "basis": "before" if rule["before_coupon"] else "after",
            }
            delay = 0
            if op == "before":
                delay = {"late_change": 1070, "reversed": 1400}.get(mode, 0)
            offsets = [] if mode in ("no_change", "no_both") else [delay]
            if mode == "duplicate" and op == "lower":
                offsets.append(2180)
            tasks = [
                [pool.submit(dispatch, i, record, ready + ms) for i in (0, 1)]
                for ms in offsets
            ]
            log.append(
                {
                    "start": start,
                    "ready": ready,
                    "op": op,
                    "hooks": row["hooks"],
                    "record": record,
                    "tasks": tasks,
                }
            )
        for entry in log:
            entry["sent"] = [[f.result() for f in pair] for pair in entry.pop("tasks")]
        return log, revoked

    def control():
        result = []
        for t in range(first, first + 5):
            wait(zero, t * 1000 + 240)
            result.append(charge(ask, pid, zero))
        return result

    with ThreadPoolExecutor(22) as pool:
        readers = [
            pool.submit(read, box, i, i == typed, anchors[i], zero, streams[i])
            for i in (0, 1)
        ]
        worker = pool.submit(price)
        shipping = pool.submit(settings)
        refs = pool.submit(control)
        lanes = {
            k: pool.submit(
                lane,
                k,
                subscriptions[k],
                phones.screens[i],
                phones,
                zero,
                ask,
                pid,
                streams[typed if k == "tag" else 1 - typed],
            )
            for i, k in enumerate(keys)
        }
        log, revoked = shipping.result()
        worker = worker.result()
        readings = [r.result() for r in readers]
        lanes = {k: v.result() for k, v in lanes.items()}
        controls = refs.result()
    release = next((entry["ready"] for entry in log if entry["op"] == "before"), None)
    screens = phones.finish(
        start=release if release is not None else first * 1000,
        end=(first + (lag + span if lag is not None else 5)) * 1000,
        eligible=lag is not None and revoked is None,
    )
    require(not ask("shipping_change", op="close")["enabled"])
    after = charge(ask, pid, zero)
    require(after["quote"] == initial["quote"])
    ask("discovery", op="cancel")
    final = ask("mail", op="step", price=None, terms=None, fire=False, send=True)
    require(final["price"] == 150000 and not final["calls"])
    require(ask("orders") == {"count": 0})
    return {
        "n": n,
        "case": list(case),
        "typed": typed,
        "initial": initial,
        "worker": worker,
        "readings": readings,
        "log": log,
        "release": release,
        "revoked": revoked,
        "controls": controls,
        "lanes": lanes,
        "screens": screens,
        "unknown": phones.errors,
        "after": after,
        "orders": 0,
        "remaining": final["tasks"],
    }


def measure(smoke, *, cases=PLAN, keys=KEYS, output=OUT, progress=PROGRESS):
    require(smoke or not output.exists())
    report = (
        json.loads(progress.read_bytes())
        if progress.exists() and not smoke
        else {"smtp": SERVER_PIN, "wpc": PIN, "rows": []}
    )
    rows = report["rows"]
    plan = (1, 22) if smoke else tuple(range(len(cases)))
    require([r["case"] for r in rows] == [list(cases[i]) for i in plan[: len(rows)]])
    with (
        ExitStack() as stack,
        lab() as box,
        store(inbox=box, shipping_events=True) as (ask, pid),
    ):
        versions = ask("versions")
        require(report.setdefault("versions", versions) == versions)
        phones = TimedSession(stack)
        start = len(rows)
        p = start % 8
        phones.screens = phones.screens[p:] + phones.screens[:p]
        for j in range(start, len(plan)):
            if j > start:
                # If delivery was held until after expiry, both subscriptions
                # can still be pending. WPC refuses duplicate enrollment.
                previous = ask("mail", op="read")
                require(previous["tasks"] == [0, 0] and not previous["calls"])
                for i, state in enumerate(previous["states"]):
                    if state != "pending":
                        require(ask("mail", op="enrol", index=i)["success"] is True)
                require(ask("mail", op="read")["states"] == ["pending", "pending"])
            with TemporaryDirectory() as folder:
                r = trial(
                    plan[j], box, ask, pid, phones, Path(folder), cases[plan[j]], keys
                )
            rows.append(r)
            phones.screens.append(phones.screens.pop(0))
            if not smoke:
                publish(progress, compact(report))
            print(
                j,
                r["case"],
                [len(x["events"]) for x in r["readings"]],
                [k for k, s in r["screens"].items() if s["score"]["confirmed"]],
                r["unknown"],
                flush=True,
            )
            if smoke:
                print(r["log"], r["readings"], flush=True)
    if not smoke:
        with output.open("xb") as stream:
            stream.write(compact(report) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--measure", action="store_true")
    measure(cli.parse_args().smoke)

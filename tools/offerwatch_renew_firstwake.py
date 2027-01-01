"""Small local FirstPlan clock and change queue. No transport or delivery rights."""

import argparse
import json
import queue
import sys
import time

if __package__:
    from . import offerwatch_renew_firstplan as plan
elif __file__.endswith("offerwatch_renew_firstwake.py"):
    import offerwatch_renew_firstplan as plan
else:
    import Plan as plan

need = plan.need


def millis():
    return time.time_ns() // 1000000


def alarms(document, store, *, delay=600, backup=False):
    plan.valid(document)
    need(
        store == document["store"]
        and type(delay) is int
        and 0 <= delay <= 60000
        and type(backup) is bool
    )
    # The end of a saving matters too. It may be the user's next above-limit observation.
    shifts = [delay, delay + 3400] if backup else [delay]
    return sorted(
        {
            edge * 1000 + shift
            for edge in plan.boundaries(document)[1:-1]
            for shift in shifts
            if edge * 1000 + shift < document["until"] * 1000
        }
    )


def accept(message, store, last, now):
    need(type(message) is dict and set(message) == {"store", "seq", "at"})
    need(
        message["store"] == store
        and type(message["seq"]) is int
        and 0 < message["seq"] < 2**53
    )
    need(type(message["at"]) is int and 0 < message["at"] <= now)
    if message["seq"] <= last:
        return "duplicate"
    if message["seq"] > last + 1:
        return "gap"
    return "update"


def clock(timers, until, store, notices, *, now=millis):
    """Wait for a deadline or a push. A gap still triggers a fresh check.

    The caller owns the queue and must verify the source before enqueuing.
    """
    need(
        type(until) is int
        and until > 0
        and type(timers) is list
        and all(type(t) is int and 0 < t < until for t in timers)
        and timers == sorted(set(timers))
    )
    index = last = 0
    while (tick := now()) < until:
        if index < len(timers) and tick >= timers[index]:
            due = timers[index]
            while index < len(timers) and tick >= timers[index]:
                index += 1
            yield {"cause": "clock", "due": due, "at": tick}
            continue
        if notices is None and index == len(timers):
            return
        cutoff = timers[index] if index < len(timers) else until
        timeout = min(60, (cutoff - tick) / 1000)
        if notices is None:
            time.sleep(timeout)
            continue
        try:
            msg = notices.get(timeout=timeout)
        except queue.Empty:
            continue
        tick = now()
        if tick >= until:
            return
        cause = accept(msg, store, last, tick)
        if cause != "duplicate":
            last = msg["seq"]
            yield {"cause": cause, "due": msg["at"], "seq": last, "at": tick}


def merge(event, last_check, ms=850):
    """Only a more recent read can cover a change notice."""
    need(type(ms) is int and 0 <= ms <= 5000)
    if last_check is None:
        return False
    need(type(last_check) is int and last_check <= event["at"])
    return event["at"] - last_check < ms and (
        event["cause"] == "clock" or last_check >= event["due"]
    )


def transition(watch, reply, now):
    """A trusted adapter checks the live cart. Reject cross-item and expired evidence."""
    need(
        type(watch) is dict
        and set(watch) == {"store", "sku", "prior", "enabled", "limit"}
    )
    need(
        type(reply) is dict
        and set(reply)
        == {
            "store",
            "sku",
            "price",
            "fee",
            "total",
            "stock",
            "quantity",
            "currency",
            "checked",
            "expires",
            "errors",
        }
    )
    need(type(watch["enabled"]) is bool and type(now) is int)
    need(
        all(
            type(reply[k]) is int
            for k in ("price", "fee", "total", "quantity", "checked", "expires")
        )
    )
    need(
        all(type(watch[k]) is int and 0 < watch[k] < 10**10 for k in ("prior", "limit"))
    )
    need(
        all(
            type(watch[k]) is str and 0 < len(watch[k]) <= 48 and watch[k] == reply[k]
            for k in ("store", "sku")
        )
    )
    need(
        0 < reply["price"] <= reply["total"] < 10**10
        and reply["fee"] >= 0
        and reply["total"] == reply["price"] + reply["fee"]
        and reply["quantity"] == 1
        and reply["currency"] == "KRW"
    )
    if not (
        watch["enabled"]
        and reply["stock"] is True
        and reply["errors"] == []
        and 0 < reply["checked"] <= now < reply["expires"]
        and now - reply["checked"] < 30000
    ):
        return "hold"
    return (
        "candidate" if watch["prior"] > watch["limit"] >= reply["total"] else "observe"
    )


def demo():
    start = 1900000000
    r = {
        "from": start,
        "freeFrom": 100000,
        "delivery": 5000,
        "coupon": 3000,
        "through": start + 59,
    }
    doc = {
        "store": "trial",
        "asof": start,
        "until": start + 180,
        "steps": [r, r | {"from": start + 120, "freeFrom": 110000}],
    }
    return {
        "boundaries": plan.boundaries(doc),
        "checks_ms": alarms(doc, "trial"),
        "with_retry_ms": alarms(doc, "trial", backup=True),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("demo", "times", "review"))
    p.add_argument("--store")
    p.add_argument("--backup", action="store_true")
    args = p.parse_args()
    try:
        if args.action == "demo":
            out = demo()
        else:
            raw = sys.stdin.buffer.read(plan.LIMIT + 1)
            need(len(raw) <= plan.LIMIT)
            if args.action == "times":
                doc = plan.read(raw.decode("utf-8-sig"), "json")
                out = {"checks_ms": alarms(doc, args.store, backup=args.backup)}
            else:
                doc = json.loads(raw, object_pairs_hook=plan.terms.unique)
                out = {"action": transition(doc["watch"], doc["reply"], millis())}
        print(json.dumps(out))
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        RecursionError,
        OSError,
    ):
        raise SystemExit("Hold. Check the clock, scope and current cart.")

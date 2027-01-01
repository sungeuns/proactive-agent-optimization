"""Enumerate short seller histories against the real watch and a synthetic guest cart."""

from collections import Counter
from itertools import product
from types import SimpleNamespace
from unittest.mock import patch

from optional.cutoff_live import policy
from tools import cutoff as k
from tools import cutoff_demo as demo
from tools.sale_times import require


def announcement(symbol, now):
    number = 1 if symbol in "+!" else 1 + ord(symbol.upper()) - ord("A")
    event = demo.event(number, 1, 60 if symbol == "+" else 30) | {"ready": now}
    if symbol.islower():
        return {
            f: event[f] for f in ("origin", "product", "ready", "expires", "instance")
        } | {"cancel": True}
    if symbol == "!":
        event["total"] = 100001
    return event


def run():
    results = Counter()
    fetch = SimpleNamespace(traffic=[])

    def initial(*_):
        return [111000, 2500, 0, 113500], "hidden"

    def cart(*_):
        return [97500, 2500, 0, 100000], "hidden", {f: msg[f] for f in k.EXTRA}

    with (
        patch.object(k.s, "quote", initial),
        patch.object(k, "recheck", cart),
        patch.object(k.c, "millis", lambda: now),
    ):
        for twice, seq in product((False, True), product("AaBbCc+!", repeat=5)):
            now = demo.BASE
            watch = k.Watch(policy("json", now), "key", twice)
            watch.tick(None, lambda: None, fetch)
            blocked = set()
            shown = []
            pending = None
            for symbol in seq:
                now += 2000
                msg = announcement(symbol, now)
                ref = msg["instance"]
                if symbol.islower():
                    blocked.add(ref)
                row = watch.tick(msg, lambda: None, fetch)
                require(row["spent"] <= 4 and "hidden" not in str(row))
                results["messages"] += 1
                if row["hide"]:
                    require(pending is not None and row["hide"] == [len(shown)])
                    if symbol.islower():
                        require(pending == ref)
                    pending = None
                    results["retired"] += 1
                if row["alerts"]:
                    (a,) = row["alerts"]
                    require(not pending and ref not in blocked and ref not in shown)
                    shown.append(ref)
                    pending = ref
                    require(len(shown) <= 1 + twice and len(shown) == a["number"])
                    require(
                        now + 3000 <= a["hide_by"] <= msg["end"] * 1000 - k.GUARD
                        and a["total"] == 100000
                    )
                    results["sent"] += 1
                if pending:
                    require(pending not in blocked)
            results["runs"] += 1
    return dict(results)


if __name__ == "__main__":
    counts = run()
    require(counts["runs"] == 65536 and counts["messages"] == 327680)
    print(counts)

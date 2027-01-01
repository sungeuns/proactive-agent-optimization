"""Replay two synthetic announcements through the actual decision rules. Offline."""

from unittest.mock import Mock, patch

from tools import cutoff as k

BASE = 1900000000000


def event(i, at, end):
    return {
        "product": [11, "LEAD-B"],
        "origin": k.c.LAB,
        "total": 100000,
        "ready": BASE + at * 1000,
        "expires": BASE + (at + 70) * 1000,
        "start": BASE // 1000 + at,
        "instance": f"00000000-0000-4000-8000-{i:012d}",
        "end": BASE // 1000 + end,
    }


def demo():
    p = {
        "origin": k.c.LAB,
        "item": [11, "LEAD-B", 100000],
        "shipping": 2500,
        "interval": 1,
        "budget": 4,
        "until": BASE // 1000 + 120,
    }
    summary = {}
    for mode in k.MODES:
        issued = []
        stamp = [BASE]
        with (
            patch.object(k.c, "millis", lambda clock=stamp: clock[0]),
            patch.object(
                k.s, "quote", return_value=([111000, 2500, 0, 113500], "demo")
            ),
            patch.object(k, "recheck") as read,
        ):
            w = k.Watch(p, mode, False)
            fetch = Mock(traffic=[])
            w.tick(None, lambda: None, fetch)
            for n, msg in enumerate((event(1, 5, 14), event(2, 21, 34)), 1):
                stamp[0] = BASE + (12000 if n == 1 else 22000)
                read.return_value = (
                    [97500, 2500, 0, 100000],
                    "demo",
                    {key: msg[key] for key in k.EXTRA},
                )
                r = w.tick(k.project(msg, mode), lambda: None, fetch)
                if r["alerts"]:
                    issued.append(n)
            summary[mode] = {"at_sale": issued, "rechecks": read.call_count}
    return {"simulation": True, "one_alert": summary}

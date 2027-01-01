"""Filter a permitted private check in a single synthetic KRW store. No I/O."""

import re

TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}")


def number(value):
    return type(value) is int and 0 <= value < 2**53


def valid(s):
    return type(s) is str and TOKEN.fullmatch(s) is not None


def decide(watch, notice, scope, now):
    """Inputs are already associated with one trusted seller by the caller.
    'check' still needs a fresh private quote. No output authorizes delivery.
    """
    if (
        not number(now)
        or type(watch) is not dict
        or set(watch) != {"permit", "sku", "coupon", "zone", "cap", "from", "until"}
        or watch["permit"] is not True
        or not all(valid(watch[k]) for k in ("sku", "coupon"))
        or watch["zone"] not in ("KR", "JP")
        or not all(number(watch[k]) for k in ("cap", "from", "until"))
        or not watch["from"] <= now < watch["until"]
        or type(notice) is not dict
        or set(notice) != {"sku", "coupon", "rev", "state", "from", "until"}
        or any(watch[k] != notice[k] for k in ("sku", "coupon"))
        or notice["state"] != "live"
        or not all(number(notice[k]) for k in ("rev", "from", "until"))
        or not notice["rev"]
        or not notice["from"] <= now < notice["until"]
    ):
        return "hold"
    # The notice alone permits a fresh query. Only a complete, current floor
    # from the same revision can suppress that query.
    if (
        type(scope) is not dict
        or set(scope)
        != {"sku", "coupon", "rev", "from", "until", "complete", "minimum_krw"}
        or not all(number(scope[k]) for k in ("rev", "from", "until"))
        or any(scope[k] != notice[k] for k in ("sku", "coupon", "rev"))
        or not notice["from"]
        <= scope["from"]
        <= now
        < scope["until"]
        <= notice["until"]
        or scope["complete"] is not True
        or type(scope["minimum_krw"]) is not dict
        or set(scope["minimum_krw"]) != {"KR", "JP"}
        or not all(number(v) for v in scope["minimum_krw"].values())
    ):
        return "check"
    return "skip" if scope["minimum_krw"][watch["zone"]] > watch["cap"] else "check"


def example():
    notice = {
        "sku": "UTC",
        "coupon": "save10",
        "rev": 2,
        "state": "live",
        "from": 100,
        "until": 160,
    }
    terms = {k: v for k, v in notice.items() if k != "state"} | {
        "complete": True,
        "minimum_krw": {"KR": 90000, "JP": 105000},
    }
    watches = [
        {
            "sku": "UTC",
            "coupon": "save10",
            "permit": i < 32,
            "zone": "KR" if i < 2 else "JP",
            "cap": 100000,
            "from": 90,
            "until": 170,
        }
        for i in range(36)
    ]
    samples = {}
    for name, case in [
        ("current", terms),
        ("older", terms | {"rev": 1}),
        ("incomplete", terms | {"complete": False}),
        ("expired", terms | {"until": 120}),
    ]:
        choices = [decide(w, notice, case, 120) for w in watches]
        samples[name] = {k: choices.count(k) for k in ("hold", "skip", "check")}
    return samples

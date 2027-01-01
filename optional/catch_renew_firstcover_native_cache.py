"""Inspect native shipping filter calls and time boundaries for matched guest carts."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstcover_native_cache_live as lab

need = lab.need
RAW = lab.ROOT / "results/measured/catch-renew-firstcover-native-cache.json"
PIN = "72b195b6089e8ad6f93ac125a75ed1819f12e044d35f8d14d6a8fe0940523a56"


def validate_trace(trace, start, end):
    _, a, b, codes, size, _, _, _ = trace
    need(start // 1000 <= a <= b <= end // 1000 and codes == [200] and size > 0)


def reconcile(shop, zone, audit):
    strict = audit.strict
    version = shop["version"]
    strict(
        [version["wordpress"], version["woocommerce"], version["timezone"]],
        ["7.2", "11.4.1", zone],
    )
    strict(shop["orders"], [0])
    ids = shop["ids"]
    need(len(ids) == 3 and ids == sorted(set(ids)))
    stamp = shop["initial"]
    need(179 <= stamp["until"] - stamp["at"] <= 180)
    last = stamp["at"] * 1000
    stop = audit.number(shop["deadline"], 1)
    periods = {}
    for key, trace in enumerate(shop["prime"]):
        audit.cart(trace, key)
        need(last // 1000 <= trace[1] <= trace[2] < stop // 1000)
        strict(trace[3], [200, 200, 201, 201, 200])
        last = trace[2] * 1000
    need(len(shop["prime"]) == 3)
    for key, (mode, grant) in enumerate(zip(lab.MODES, shop["grants"], strict=True)):
        start, end = periods[mode] = audit.grant(grant, key)
        need(last <= start < end == stop and end - start < 60000)
        validate_trace(grant["cart"], last, start)
        last = start
    for index, (_, rate, _) in enumerate(lab.CHECKS):
        stamp, settings = shop["steps"][index]
        strict(settings, [rate, 110001])
        need(179 <= stamp["until"] - stamp["at"] <= 180)
    need(len(shop["steps"]) == len(lab.CHECKS))
    order = lab.MODES if zone == "UTC" else lab.MODES[::-1]
    labels = [label for label, *_ in lab.CHECKS]
    labels.extend("fixed" + str(i + 1) for i in range(lab.REPEATS))
    labels.extend(["expired", "expiredAgain", "force"])
    results = {mode: Counter() for mode in order}
    for i, (label, (name, event)) in enumerate(
        zip(labels, shop["events"], strict=True)
    ):
        strict(name, label)
        strict(list(event), list(order))
        if i < len(lab.CHECKS):
            stamp = shop["steps"][i][0]
            need(last // 1000 <= stamp["at"] <= event[order[0]][0] // 1000)
        for mode in order:
            start, end, record = event[mode]
            need(last <= start <= record["at_ms"] <= end)
            need(end < stamp["until"] * 1000)
            validate_trace(record["cart"], start, end)
            last = end
            expired = label in ("expired", "expiredAgain", "force")
            need(start >= stop if expired else end < stop)
            calls = audit.number(record["calculations"])
            fixed = label.startswith("fixed")
            need(calls <= 1)
            if mode == "refresh" or label == "force":
                need(calls == 1)
            charge = 5001 if label == "tooMuch" else 5000
            stock = label != "out"
            supported = not expired and charge == 5000 and stock
            actual = record["cart"][6][2]
            wanted = 0 if supported else charge
            need(actual in (0, charge))
            if mode != "default" or label == "force":
                need(actual == wanted)
            ok = actual == 0 and supported
            saved = charge if ok and calls else 0
            audit.offered(
                record,
                lab.MODES.index(mode),
                ok=ok,
                period=periods[mode],
                saved=saved,
                fee=actual,
                stock=stock,
            )
            counter = results[mode]
            counter.update(
                reads=1,
                responseBody=audit.number(record["cart"][4], 1),
                calculations=calls,
                mismatches=int(actual != wanted),
                unsupportedFree=int(not supported and actual == 0),
            )
            if fixed:
                counter.update(
                    unchangedReads=1,
                    unchangedCalculations=calls,
                    unchangedWrong=int(actual != wanted),
                )
            if label.startswith("expired"):
                counter.update(
                    expiredReads=1,
                    expiredCalculations=calls,
                    expiredWrong=int(actual != wanted),
                )
    return results


def summarize(data, audit):
    audit.strict(data["sources"], lab.sources())
    total = {m: Counter() for m in lab.MODES}
    for shop, zone in zip(data["stores"], lab.base.ZONES, strict=True):
        for mode, result in reconcile(shop, zone, audit).items():
            total[mode].update(result)
    return total


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)

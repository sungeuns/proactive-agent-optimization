"""Validate order, cache states, timestamps, snapshots and receipt controls offline."""

import hashlib
import json

from optional.settle_boot import FIXED, PLUGIN, REPORT, START
from optional.settle_serial_check import body
from optional.settle_woo import same, stamp
from tools.sale_times import require

LABELS = ("auto", "off", "warm", "idle", "same_tick", "cache", "auto_again")


def check(data, fixed):
    labels = LABELS + (("missing",) if fixed else ())
    same(
        data["plugins"],
        {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in ([PLUGIN, START] if fixed else [PLUGIN])
        },
    )
    same(data["inventory"], {"units": 1, "orders": 0, "held": 0, "reservations": 0})
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    require(data["sessions"] == len(data["rows"]) == len(labels))
    stale = []
    extra = []
    previous_ns = previous_us = 0
    for i, (label, row) in enumerate(zip(labels, data["rows"], strict=True)):
        require(label == row["case"])
        ini, edit = row["init"], row["edit"]
        old = ini["state"]
        new = edit["state"]
        stamp(old[1], previous_us + 1)
        stamp(new[1], old[1])
        require(old[0] == 201 + i * 2 and ini["fee"] == 0 and ini["saved"] is True)
        require(edit["saved"] is (None if label == "idle" else label != "same_tick"))
        if label == "idle":
            same(new, old)
        else:
            require(new[0] == old[0] + 1)
        fee = 0 if label in ("idle", "same_tick") else 2200
        same(edit["fee"], fee)
        auto = label not in ("off", "warm")
        for fresh in (False, True):
            t = row["fresh" if fresh else "trace"]
            guest_fee = fee if fresh or label == "off" else 0
            clear = not fixed or fresh or label in ("cache", "idle")
            before = [(fee if fresh else 0) if auto else None, None]
            same(t["initial"], before)
            warmed = [None, 0] if label == "warm" and not fresh else before
            same(t["cache"], warmed)
            same(t["resumed"], warmed)
            same(t["body"], body(guest_fee, clear))
            cache = label == "cache" and not fresh
            source = old if cache else new
            values = {"_rev": source[0]}
            if fixed and (fresh or label != "missing"):
                values["_written_us"] = source[1]
            first, last = t["reads"]
            for read in (first, last):
                same(read[2:], [fee, new, values])
            a, b = t["fees"]
            (p,) = t["panel"]
            for event in (a, b, p):
                same(event[1:], [guest_fee])
            times = [t["entry"], t["plugins"]]
            if fresh:
                require(t["gate"] == [])
            else:
                left, right = t["gate"]
                times = [
                    ini["begin"],
                    ini["done"],
                    *times,
                    left,
                    row["woke"],
                    edit["begin"],
                    edit["done"],
                    row["release"],
                    right,
                ]
            times.extend([t["loaded"], first[0], a[0], b[0], p[0], last[0], t["done"]])
            for when in times:
                previous_ns = stamp(when, previous_ns + 1)
            previous_us = stamp(t["start_us"], previous_us + 1)
            if fresh or label == "idle":
                require(new[1] < previous_us)
            else:
                require(old[1] < previous_us < new[1])
            previous_us = stamp(first[1], max(previous_us, new[1]) + 1)
            previous_us = stamp(last[1], previous_us + 1)
            if not fresh:
                if clear and guest_fee != fee:
                    stale.append(label)
                if not clear and guest_fee == fee:
                    extra.append(label)
    return {
        "cases": len(labels),
        "old_total_passed": stale,
        "correct_total_held": extra,
    }


if __name__ == "__main__":
    for fixed, path in [(False, REPORT), (True, FIXED)]:
        print(path.name, check(json.loads(path.read_bytes()), fixed))

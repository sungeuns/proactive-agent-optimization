"""Rebuild all expected measurements from intervention order, including negative controls."""

import hashlib
import json

from optional.settle_serial import PLUGIN, REPORT
from optional.settle_woo import amounts, same, stamp
from tools.sale_times import require

# label, revision increment, final packing, update result, clear flag
SCENARIOS = (
    ("idle", 0, 0, None, True),
    ("same", 0, 0, False, True),
    ("same_tick", 1, 0, True, False),
    ("missing", 1, 2200, True, False),
    ("fixed", 0, 2200, True, True),
    ("tick", 1, 2200, True, False),
    ("cache", 1, 2200, True, True),
    ("late", 1, 2200, True, True),
)


def body(fee, clear):
    return {"packing": fee, "cart": amounts(fee), "clear": clear}


def verify(data):
    require(data["plugin"] == hashlib.sha256(PLUGIN.read_bytes()).hexdigest())
    same(data["inventory"], {"units": 1, "orders": 0, "held": 0, "reservations": 0})
    require(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2"
    )
    require(len(data["rows"]) == data["sessions"] == len(SCENARIOS))
    prior = 0
    delays = []
    unsafe = []
    for i, (case, delta, fee, saved, clear) in enumerate(SCENARIOS):
        row = data["rows"][i]
        require(row["case"] == case)
        initial = [101 + 2 * i, 0]
        final = [initial[0] + delta, fee]
        for name, db, ok in (("init", initial, True), ("edit", final, saved)):
            same(row[name]["db"], db)
            require(row[name]["saved"] is ok)
        t, f = row["trace"], row["fresh"]
        gate = t["gate"]
        r1, r2 = t["reads"]
        r3, r4 = f["reads"]
        (p,) = t["panel"]
        (q,) = f["panel"]
        late = case == "late"
        same(r1[1:], [initial, initial, None if case == "missing" else initial[0]])
        second = initial if late else final
        value = (
            None if case == "missing" else initial[0] if case == "cache" else second[0]
        )
        same(r2[1:], [second, initial, value])
        for read in (r3, r4):
            same(read[1:], [final, final, final[0]])
        same([p[1:], q[1:]], [[0], [fee]])
        same([t["db"], f["db"]], [final, final])
        same(gate["body"], body(0, True if late else None))
        same(t["body"], body(0, clear))
        same(f["body"], body(fee, True))
        require(f["gate"] == [])
        events = [row["init"]["start"], row["init"]["done"], r1[0], p[0]]
        if late:
            events.append(r2[0])
        events.extend(
            [
                gate["begin"],
                row["woke"],
                row["edit"]["start"],
                row["edit"]["done"],
                row["release"],
                gate["resume"],
            ]
        )
        if not late:
            events.append(r2[0])
        events.extend([t["done"], r3[0], q[0], r4[0], f["done"]])
        for event in events:
            prior = stamp(event, prior + 1)
        delays.append((gate["resume"] - gate["begin"]) / 1e6)
        if t["body"]["clear"] and t["body"]["cart"] != f["body"]["cart"]:
            unsafe.append(case)
    return {
        "cases": len(delays),
        "stale_clear": unsafe,
        "pause_ms": [round(min(delays), 3), round(max(delays), 3)],
    }


if __name__ == "__main__":
    print(verify(json.loads(REPORT.read_bytes())))

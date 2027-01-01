"""Verify arm assignments, every response, the actual ledger and elapsed times."""

import json
from hashlib import sha256
from statistics import median

from . import catch_renew_firstgrant_time_live as live

need = live.need
OUT = live.race.ROOT / "results/catch-renew-firstgrant-time.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "9e8263e87ff1a78fa21d6a7919819a4d166c3df4c8e90585f2fee14f87aa2cf0"


def summarize(data):
    need(data["sources"] == live.sources())
    order = []
    for i in range(6):
        names = ["direct", "serial", "batch"]
        for same in (bool(i % 2), not bool(i % 2)):
            order.extend((route, same) for route in names[i % 3 :] + names[: i % 3])
    result = {}
    for (route, same), row in zip(order, data["trials"], strict=True):
        need(row["same"] is same and row["route"] == route)
        ledger = row["ledger"]
        n = 1 if same else 12
        need(
            ledger["counts"] == {"held": n}
            and ledger["leftA"] == ledger["leftB"] == 12 - n
            and ledger["budgetLeft"] == (12 - n) * 5000
        )
        need(len(row["clocks"]) == 12)
        durations = []
        replies = {}
        for i, (start, end, record) in enumerate(row["clocks"]):
            need(0 <= start < end)
            key = f"C{0 if same else i}"
            expiry = record["expires"]
            need(ledger["at"] < expiry <= ledger["at"] + 10000 < ledger["until"])
            need(
                record
                == {
                    "cart": key,
                    "a": 1,
                    "b": 1,
                    "amount": 5000,
                    "cutoff": ledger["until"],
                    "expires": expiry,
                    "state": "held",
                    "taken": None,
                }
            )
            need(replies.setdefault(key, record) == record)
            durations.append(end - start)
        span = max(c[1] for c in row["clocks"]) - min(c[0] for c in row["clocks"])
        label = route + ("-same" if same else "-unique")
        out = result.setdefault(label, {"burstNs": [], "roundtripNs": []})
        out["burstNs"].append(span)
        out["roundtripNs"].extend(durations)
    total = {
        k: {
            "medianBurstMs": round(median(row["burstNs"]) / 1e6, 3),
            "medianCallMs": round(median(row["roundtripNs"]) / 1e6, 3),
            "within200ms": sum(v < 200000000 for v in row["roundtripNs"]),
            "n": len(row["roundtripNs"]),
        }
        for k, row in result.items()
    }
    return {
        "total": total,
        "measurements": result,
        "scope": "Already running workers on one host. The barrier releases twelve local callers. No wait for staggered arrivals, browser, network or payment.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))

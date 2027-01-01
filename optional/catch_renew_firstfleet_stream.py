"""Reconcile offline transport totals with a separately reconstructed historical timeline."""

import json
from hashlib import sha256

from . import catch_renew_firstfleet_stream_live as live

need = live.need
OUT = live.ROOT / "results/catch-renew-firstfleet-stream.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "219af7d072f043b82585d5db0b8baeca360b9e4bb2ac8071a45e88153b70b196"


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def summarize(data):
    wire = live.wire.frozen()
    need(data["pins"] == live.pins() and data["wire"] == wire["sha256"])
    n = data["matched"]
    need(n == wire["products"] == 53511)
    stats = data["editions"]
    total = stats["rows"]
    need(stats["ticks"] == wire["pressure"]["ticks"] == 41760)
    need(total - n + 20069 == stats["versions"] == wire["kinds"]["P"] - 15)
    need(
        0 < stats["repeated"] < total
        and 0 < stats["unknown"] < total
        and stats["empty"] == 2
    )
    hist = data["histogram"]
    need(sum(hist.values()) + 1 == stats["ticks"] and set(hist) == set("1234"))
    start = -(-n // 100)
    pages = start + sum(int(k) * v for k, v in hist.items())
    m = data["main"]
    need(m["gets"] == pages == 44505)
    need(m["received"] > m["body"] > m["sent"] > 0)
    r = data["recovery"]
    need(r["gets"] == r["retryGET"] + r["shortGET"] + r["longGET"])
    need(
        r["blocked"] == 1
        and r["retryGET"] == 4
        and 8 <= r["shortGET"] <= 32
        and r["longGET"] == 1 + start
    )
    return {
        "total": {
            "gets": pages,
            "firstGets": start,
            "bytes": m["sent"] + m["received"],
            "steadyChanges": total - n,
            "matched": n,
            "periods": stats["ticks"],
            "recoveryGets": r["gets"],
        },
        "measure": "One local HTTP/1.0 consumer. Price projections in source units. No private cart or device notifications.",
        "shortCatchup": r["shortGET"],
        "expiredHistory": r["longGET"],
        "faultBytes": r["sent"] + r["received"],
    }


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["total"]))

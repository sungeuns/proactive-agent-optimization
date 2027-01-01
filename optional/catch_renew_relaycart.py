"""Audit the four releases, every socket receipt, HTTP trace and observed desktop."""

import base64
import json
import struct
import sys
import zlib
from collections import Counter
from datetime import datetime
from itertools import pairwise

from . import catch_renew_floor as prior
from . import catch_renew_relaycart_capture as capture
from . import catch_renew_relaycart_history as history
from . import catch_renew_relaycart_live as live
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "53aad19389e0f076186ecb1c8f5bac0f6383e778c69d9cc9f6107935e6900edf",
    "repeat": "007a6de240ce021d8f0b9a324f52a5b2319b17cfe22fa4181f02483a8206208f",
}
OUT = capture.path("first").with_name("catch-renew-relaycart.json")
MS = 10**6
N = 2048
LIMIT = 3600 * MS
ORDER = {
    "stable": "private fresh full last",
    "delivery": "first shipping full",
    "drop": "first shipping full",
    "fee": "fresh first shipping full last",
    "late": "fresh full last",
    "revoke": "last",
}
PATHS = [
    (s, f, a)
    for s, methods in ORDER.items()
    for f in ["html", "ld"]
    for a in methods.split()
]


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    data = json.loads(raw)
    need(data["mode"] == mode)
    same(data["sources"], capture.sources(), "changed trial source")
    return data["shop"]


def times(raw, count, start):
    try:
        stream = zlib.decompressobj()
        binary = stream.decompress(base64.b64decode(raw, validate=True), 4 * count + 1)
        need(stream.eof and not stream.unused_data)
    except zlib.error as e:
        raise ValueError("invalid arrival series") from e
    need(len(binary) == count * 4)
    ticks = struct.unpack(f">{count}I", binary)
    need(all(x <= y for x, y in pairwise(ticks)))
    need(not ticks or ticks[0] >= start // 1000)
    return ticks


def terms(scene, k):
    surcharge = int(scene == "fee" and k in (2, 3))
    return (
        4000 + int(k in {"delivery": (1, 2), "drop": (0, 1)}.get(scene, ())),
        surcharge,
    )


def impression(run, wants, eligible):
    frames = run["frames"]
    issued = run["issued"]
    need(len(frames) == 255 and len(issued) <= int(wants is not None))
    if issued:
        ((t, done, index),) = issued
        need(wants <= t < LIMIT and done >= t and index > 0)
    unknown = int(frames[0][0] > 100 * MS)
    last = 0
    head = None
    last_visible = 0
    span = segments = 0
    for j, (at, what) in enumerate(frames):
        need(type(at) is int and at >= 20 * j * MS and at >= last)
        need(what in ("unknown", "blank", "99000"))
        unknown += int(what == "unknown" or at - last > 100 * MS)
        if what == "99000":
            need(issued and t <= at < 5000 * MS)
            if head is None:
                segments += 1
                head = at
            span = max(span, at - head)
            last_visible = at
        else:
            head = None
        last = at
    if unknown:
        return "unknown"
    if segments == 0:
        return "miss" if eligible else "quiet"
    need(segments == 1)
    if span < 1000 * MS or not any(
        last_visible < at < 5000 * MS and what == "blank" for at, what in frames
    ):
        return "short"
    return "shown" if eligible else "wrong"


def release(sn, base, expected, earliest, full=True):
    a, b, x = sn[:3]
    need(earliest <= a <= b)
    need(base + a // MS <= x["before"] <= x["after"] <= base + b // MS)
    due = base + 5000
    shipping, fee = expected
    key = sha(
        f"lab|OW-A|KR|63122|KRW|1|guest|95000|{shipping}|{fee}|8192|{due}".encode()
    )[:24]
    same(
        [x[k] for k in ("stock", "unit", "charge", "fee", "until", "tag")],
        [8192, 95000, shipping, fee, due, key],
        "invalid public marker",
    )
    if full:
        need("Current price is: &#8361;95,000." in x["html"])
        product = x["offer"]
        (offer,) = product["offers"]
        need(
            product["sku"] == "OW-A"
            and offer["price"] == "95000"
            and offer["priceCurrency"] == "KRW"
        )
        need(
            int(datetime.fromisoformat(offer["validThrough"]).timestamp()) * 1000 == due
        )
    return b, key


def audit_run(run, metrics):
    scene, fmt, arm = (run[k] for k in ("scene", "fmt", "arm"))
    base = run["slate"]["base"] * 1000
    need(run["slate"]["ready"] < base and run["slate"]["state"]["counts"] == [2, 2, 0])
    need(len(run["groups"]) == 4)
    count = Counter()

    def cart(item, expected, after, *, control=False):
        a, b, x = item
        need(after <= a and a + x["ns"] <= b)
        cost = prior.cart(x, *expected, metrics)
        if not control:
            count["carts"] += 1
            count["httpBytes"] += cost["tx"] + cost["rx"]
            count["cpuUs"] += cost["cpu"]
        else:
            count["controls"] += 1
        return b

    def verify(sn, expected, earliest):
        b, key = release(sn, base, expected, earliest, False)
        (trace,) = sn[3]
        need(trace[:3] == ["POST", "lab-quote", 200] and len(trace) == 9)
        need(all(type(t) is int and t > 0 for t in trace[3:]))
        need(b - sn[0] >= sum(trace[6:]) and trace[4] > trace[5])
        stat = next(metrics)
        need(stat[0] == 0 and stat[2] >= stat[1] > 0 and stat[3] > 0)
        count["rechecks"] += 1
        count["httpBytes"] += trace[3] + trace[4]
        count["cpuUs"] += stat[3]
        return b, key

    need(cart(run["before"], terms(scene, 0), -30_000 * MS, control=True) < 0)
    previous = stored = None
    earliest = 0
    rows = []
    wants = None
    for k, g in enumerate(run["groups"]):
        current = terms(scene, k)
        b, key = release(g["read"], base, current, max(earliest, 650 * k * MS))
        obj = g["read"][2]
        body = live.page(obj, fmt, arm)
        marker = (
            key
            if arm in ("last", "full")
            else format(current[0], ",")
            if arm == "shipping"
            else None
        )
        need(g["digest"] == sha(body) and g["bytes"] == len(body))
        count["boardBytes"] += len(body) * N
        count["openNs"] += b - g["read"][0]
        same(g["parsed"], [95000, base + 5000, marker], "read mismatch")
        req = times(g["requests"], N, b)
        need(req[-1] <= g["sealed"] // 1000)
        t = g["sealed"]
        n = bad = ok = over = late = 0
        revoked = int(scene == "revoke" and k == 3)
        changing = scene == "late" and k == 3
        actual = (4000, 1) if changing else current
        expected = 95000 + sum(actual)
        eligible = (N - revoked) * int(expected <= 99000)
        if arm == "private":
            need(scene == "stable" and 0 < len(run["work"]) < N)
            if not k:
                for j, (job, received, result) in enumerate(run["work"]):
                    need(job[0] < LIMIT)
                    t = cart(job, actual, t)
                    need(received >= t >= req[j] * 1000)
                    t = received
                    need(result == ("candidate" if t < LIMIT else "late"))
                    ok += t < LIMIT
                    late += t >= LIMIT
                need(t >= LIMIT)
                n = len(run["work"])
            earliest = g["sealed"]
            output = expected if n else None
        else:
            need(not run["work"])
            carts = iter(g["carts"])
            rereads = iter(g["refresh"])
            if arm == "fresh" or not k or marker != previous:
                t = cart(next(carts), current, t)
                stored = 95000 + sum(current)
            if changing:
                t, updated = release(g["edit"], base, actual, t)
                need(updated != key)
            else:
                need(g["edit"] is None)
            final = marker
            if arm == "last" and t < LIMIT:
                t, final = verify(next(rereads), actual, t)
                if changing and t < LIMIT:
                    t = cart(next(carts), actual, t)
                    stored = expected
                    t, final = verify(next(rereads), actual, t)
            need(next(carts, None) is None and next(rereads, None) is None)
            withheld = arm == "last" and g["total"] is None
            if withheld:
                need(g["truth"][0] >= LIMIT)
            output = None if withheld else stored
            same(g["total"], output, "cached total")
            same(g["released"], marker if withheld else final, "released marker")
            if revoked:
                need(t <= g["revoked"])
                t = g["revoked"]
            else:
                need(g["revoked"] is None)
            n = 0 if withheld else N
            response = times(g["times"], n, t)
            need(len(g["results"]) == n)
            for j, (at, status) in enumerate(zip(response, g["results"], strict=True)):
                denied = revoked and j == N - 1
                target = (
                    "w"
                    if denied
                    else "l"
                    if at >= 3600000
                    else "o"
                    if output > 99000
                    else "c"
                )
                need(target == status and at >= req[j])
                late += status == "l"
                over += status == "o"
                ok += status == "c" and expected == output
                bad += status == "c" and expected != output
                if k == 3 and j == N - 1 and status == "c":
                    wants = at * 1000
            if n:
                t = max(t, response[-1] * 1000)
            earliest = cart(g["truth"], actual, t, control=True)
            need(earliest < 5000 * MS)
            previous = marker
        row = {
            "eligible": eligible,
            "received": n,
            "valid": ok,
            "false": bad,
            "missed": eligible - ok,
            "over": over,
            "late": late,
            "revoked": revoked,
            "actual": expected,
            "offered": output,
            "sealedMs": round(g["sealed"] / MS, 3),
            "lastMs": round(t / MS, 3),
        }
        rows.append(row)
        count.update(
            {
                key: row[key]
                for key in (
                    "eligible",
                    "received",
                    "valid",
                    "false",
                    "missed",
                    "over",
                    "late",
                    "revoked",
                )
            }
        )
    fields = (
        "carts",
        "rechecks",
        "controls",
        "boardBytes",
        "httpBytes",
        "cpuUs",
        "openNs",
        "received",
        "eligible",
        "valid",
        "false",
        "missed",
        "over",
        "late",
        "revoked",
    )
    return {
        "scenario": scene,
        "format": fmt,
        "method": arm,
        "screen": impression(run, wants, rows[-1]["eligible"] == N),
        **{k: count[k] for k in fields},
        "waves": rows,
    }


def audit(shop, reverse):
    prior.installation(shop)
    metrics = iter(shop["metrics"])
    prior.wc.audit_row(shop["warm"], "63122", "OW-A", 0, "one", metrics)
    rows = []
    for run, case in zip(shop["runs"], PATHS[::-1] if reverse else PATHS, strict=True):
        same([run[k] for k in ("scene", "fmt", "arm")], list(case), "changed order")
        rows.append(audit_run(run, metrics))
    need(next(metrics, None) is None)
    return rows


def economics():
    raw = history.OUT.read_bytes()
    need(sha(raw) == history.PIN)
    d = json.loads(raw)
    history.validate(d)
    results = []
    for activity, group in d["stores"]["cosmetics"]["cohorts"].items():
        for share, v in group["adoption"].items():
            counts = v["counts"]
            n, b, s = (counts[k] for k in ("watchers", "classes", "soloClasses"))
            large = sum(v["sizes"][k]["classes"] for k in ("tenTo99", "hundredPlus"))
            # Model one fresh cart and one receipt check for each new public
            # group, vs one personal call. Never count a repeated order as free.
            results.append(
                {
                    "activity": activity,
                    "pct": int(share),
                    "private": n,
                    "cartsOnly": b,
                    "verifyEveryGroup": 2 * b,
                    "singletonsStayPrivate": 2 * b - s,
                    "tenWatchersPerEvent": counts["largeOnly"] + large,
                }
            )
    return results


def payload():
    return {
        "sources": PINS,
        "perWave": N,
        "model": economics(),
        "runs": {k: audit(read(k), k == "repeat") for k in PINS},
    }


if __name__ == "__main__":
    data = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(data, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), data, "summary drift")
    print("Guest public check and 4 cohorts", sha(OUT.read_bytes()))

"""Six actual checkout observations with a persistent independent seller copy."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_resume_batch as batch

from . import catch_renew_keepsake_cases as design
from . import catch_renew_resume_live as base
from .catch_renew_resume_live import (
    MS,
    NS,
    device,
    feed,
    need,
    plan,
    query,
    samples,
    sleep_until,
    stamp,
)

DB = Path("/saved/store.db")
WRITES = []
ORIGINAL = base.publish
BENCH = base.benchmark


def call(op, db, body, method="-", fmt="-"):
    return json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-B",
                "-m",
                "optional.catch_renew_keepsake_worker",
                op,
                str(db),
                method,
                fmt,
            ],
            input=feed.u.pack(body),
            timeout=8,
        )
    )


def render(r, rows):
    return feed.u.render(("demo", plan.ZONE, r, rows)).decode()


def publish(prev, q, r, until):
    data = q["result"]
    body = {"csv": render(r, data["rows"])}
    if WRITES:
        body["head"] = WRITES[-1]["head"]
    a = NS()
    rec = call("save", DB, body)
    b = NS()
    WRITES.append({**rec, "start": a, "end": b})
    return ORIGINAL(prev, q, r, until)


def benchmark(ctx, rep, smoke):
    proof = BENCH(ctx, rep, smoke)
    for row, write in zip(proof, WRITES, strict=True):
        row["store"] = write
    return proof


def enroll(db, profile):
    for r in (1, 4):
        prefs = []
        for i, k in enumerate(plan.SKUS):
            j, cap = design.prefs(profile, i, k)
            if j == r:
                prefs.append({"sku": k, "mode": "continuous", "cap": cap})
        if prefs:
            raw = base.history[r - 1]
            at = feed.decode(raw)["issued"]
            device.apply(
                db,
                "join",
                packet=raw,
                head=feed.marker(raw),
                prefs=prefs,
                consent=True,
                now=at,
            )
    need(device.apply(db, "revoke", sku="OW-G", now=at + 1) == {"revoked": True})


def source(pub, until, m):
    p = pub["result"]
    body = {"current": render(6, p["rows"]), "at": p["at"], "until": until}
    if m in ("compact", "stale"):
        body["head"] = WRITES[5 if m == "compact" else 4]["head"]
    if m == "archive":
        body["archive"] = [
            [render(i, feed.decode(raw)["items"]), feed.decode(raw)["issued"]]
            for i, raw in enumerate(base.history[:5], 1)
        ]
    if m == "previous":
        body["previous"] = {
            k: feed.total(v) for k, v in feed.decode(base.history[4])["items"].items()
        }
    if m == "bit":
        first = {}
        bits = 0
        for raw in base.history[:5]:
            for i, (k, row) in enumerate(sorted(feed.decode(raw)["items"].items())):
                price = feed.total(row)
                first.setdefault(k, price)
                if price is None:
                    bits &= ~(1 << i)
                elif price > first[k]:
                    bits |= 1 << i
        body.update(first=first, bitmap=f"{bits:016x}")
    return body


def trial(ctx, desks, pool, profile, fmt, method, rep):
    faces = dict(zip(plan.FACES, desks, strict=True))
    order = list(plan.SKUS[:: -1 if rep else 1])
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "local"
        enroll(db, profile)
        page = ctx[0]("shelf", op="clock", **base.design.settings(6, 2))
        start = page["base"] * 1000
        until = start + 2000
        pub = query(ctx, "full", list(plan.SKUS))[0]
        request = source(pub, until, method)
        prices = {
            k: plan.feed.document(rec, fmt, True) for k, rec in page["catalog"].items()
        }
        need(stamp() < start and all(d.state() == "blank" for d in desks))
        job = pool.submit(samples, desks, start)
        sleep_until(start * MS)
        since = NS()
        info = call("seller", DB, request, method)
        sent = NS()
        payload = {"public": info, "prices": prices, "until": until}
        result = call("reader", db, payload, method, fmt)
        ready = NS()
        need("OW-G" not in result["picked"])
        q, values = query(ctx, "full", order)
        keys = [k for k in order if k in result["picked"]]
        before = NS()
        approved = None
        duplicate = None
        if "packet" in info and keys:
            args = (
                db,
                info["packet"].encode(),
                info["stamp"].encode(),
                render(6, q["result"]["rows"]).encode(),
                keys,
            )
            approved = batch.accept(*args)["accepted"]
            need([v["sku"] for v in approved] == keys)
            duplicate = batch.accept(*args)["accepted"]
            need(duplicate == [])
        for k in keys:
            need(values[k] == plan.PRICES[k] + 4000)
        after = NS()
        issued = {}
        for k in keys:
            if k in faces and stamp() < until - 1000:
                t = NS()
                tag = faces[k].send(k, 760)
                issued[k] = [t, NS(), tag]
        finish = NS()
        frames = job.result()
        need(all(s.state() == "blank" for s in desks))
        print(
            profile, fmt, method, len(keys), list(issued), flush=True, file=sys.stderr
        )
        return {
            "profile": profile,
            "format": fmt,
            "method": method,
            "sale": page,
            "public": pub,
            "requestBytes": len(feed.u.pack(request)),
            "response": info,
            "input": len(feed.u.pack(payload)),
            "since": since,
            "sent": sent,
            "ready": ready,
            "result": result,
            "quote": q,
            "approval": [before, after],
            "accepted": approved,
            "duplicate": duplicate,
            "issued": issued,
            "finish": finish,
            "frames": frames,
        }


if __name__ == "__main__":
    with (
        patch.object(base, "publish", publish),
        patch.object(base, "benchmark", benchmark),
        patch.object(base, "trial", trial),
        patch.object(base.design, "matrix", design.matrix),
    ):
        base.main(sys.argv[1])

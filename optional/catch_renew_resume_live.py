"""Six stored WooCommerce observations and fresh device processes inside the lab."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_resume as feed
from tools import offerwatch_renew_resume_device as device

from . import catch_renew_resume_cases as design
from . import catch_renew_wave_live as live
from .catch_renew_wave_live import (
    MS,
    NS,
    need,
    plan,
    query,
    samples,
    sleep_until,
    stamp,
)

history = []


def publish(prev, q, r, until):
    data = q["result"]
    raw = feed.u.render(("demo", plan.ZONE, r, data["rows"]))
    return feed.publish(prev, raw, data["at"], until)


def benchmark(ctx, rep, smoke):
    proof = []
    prev = None
    for r in range(1, 7):
        page = ctx[0]("shelf", op="clock", **design.settings(r, 30))
        end = page["base"] * 1000 + 30000
        board = query(ctx, "full", list(plan.SKUS))[0]
        prev = publish(prev, board, r, end)
        history.append(prev)
        carts = [query(ctx, "cart", [k])[0] for k in plan.SKUS[:: -1 if rep else 1]]
        need(stamp() < end)
        proof.append({"page": page, "board": board, "cart": carts})
        print("guest", r, len(carts), flush=True, file=sys.stderr)
    return proof


def trial(ctx, desks, pool, joined, fmt, method, rep):
    faces = dict(zip(plan.FACES, desks, strict=True))
    order = plan.SKUS[:: -1 if rep else 1]
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "local"
        old = history[joined - 1]
        at = feed.decode(old)["issued"]
        prefs = [
            {
                "sku": k,
                "cap": plan.PRICES[k] + 4000,
                "mode": "skip" if method == "skip" else "continuous",
            }
            for k in order
        ]
        need(
            device.apply(
                db,
                "join",
                packet=old,
                head=feed.marker(old),
                prefs=prefs,
                consent=True,
                now=at,
            )
            == {"count": 64}
        )
        need(device.apply(db, "revoke", sku="OW-G", now=at + 1) == {"revoked": True})
        page = ctx[0]("shelf", op="clock", **design.settings(6, 2))
        start = page["base"] * 1000
        until = start + 2000
        public = query(ctx, "full", list(plan.SKUS))[0]
        packet = publish(history[4], public, 6, until)
        rows = [
            [i, feed.decode(history[i - 1])["items"]]
            for i in {
                "now": [],
                "previous": [5],
                "baseline": [joined],
                "history": [1, 2, 3, 4, 5],
            }.get(method, [])
        ]
        prices = {
            k: plan.feed.document(product, fmt, True)
            for k, product in page["catalog"].items()
        }
        source = (
            {"packet": packet.decode(), "marker": feed.marker(packet).decode()}
            if method in feed.MODES
            else {"rows": rows}
        )
        body = feed.u.pack({"prices": prices, "until": until, **source})
        need(stamp() < start and all(s.state() == "blank" for s in desks))
        job = pool.submit(samples, desks, start)
        sleep_until(start * MS)
        since = NS()
        result = subprocess.check_output(
            [
                sys.executable,
                "-B",
                "-m",
                "optional.catch_renew_resume_reader",
                str(db),
                method,
                fmt,
            ],
            input=body,
            timeout=12,
        )
        units, selected = json.loads(result)
        ready = NS()
        need(
            units == {k: v + 4000 for k, v in plan.PRICES.items()}
            and "OW-G" not in selected
        )
        q, values = query(ctx, "full", list(order))
        decisions = {}
        issued = {}
        fresh = feed.u.render(("demo", plan.ZONE, 6, q["result"]["rows"]))
        head = feed.marker(packet)
        for k in order:
            if k not in selected or stamp() >= until - 1000:
                continue
            before = NS()
            ok = values[k] == units[k]
            if method in feed.MODES:
                item = device.apply(
                    db, "accept", packet=packet, head=head, sku=k, quote=fresh
                )["accepted"]
                need(
                    item
                    and item["witness"] == selected[k]
                    and item["total"] == values[k]
                )
            after = NS()
            decisions[k] = [before, after, ok]
            if ok and k in faces and stamp() < until - 1000:
                t = NS()
                hint = faces[k].send(k, 760)
                issued[k] = [t, NS(), hint]
        finish = NS()
        frames = job.result()
        need(all(s.state() == "blank" for s in desks))
        print(
            joined,
            fmt,
            method,
            len(selected),
            len(decisions),
            list(issued),
            file=sys.stderr,
            flush=True,
        )
        return {
            "join": joined,
            "format": fmt,
            "method": method,
            "sale": page,
            "public": public,
            "input": len(body),
            "since": since,
            "ready": ready,
            "selected": selected,
            "quote": q,
            "decisions": decisions,
            "issued": issued,
            "finish": finish,
            "frames": frames,
        }


def main(mode):
    need(mode in ("first", "repeat"))
    original = Path.read_text

    def prepare(path, *args, **kwargs):
        value = original(path, *args, **kwargs)
        if path == live.HERE / "catch_renew_clock.php":
            need(value.count("$base=time()+4") == 1)
            return value.replace("$base=time()+4", "$base=time()+5")
        return value

    with (
        patch.object(Path, "read_text", prepare),
        patch.object(live, "benchmark", benchmark),
        patch.object(live, "trial", trial),
        patch.object(plan, "matrix", design.matrix),
    ):
        live.main(mode)


if __name__ == "__main__":
    main(sys.argv[1])

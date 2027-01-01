"""Anonymous public boards and late wakeups in the isolated storefront and desktops."""

import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_choice as watch

from . import catch_renew_gather_cases as design
from . import catch_renew_wave_cases as plan
from . import catch_renew_wave_live as live
from .catch_renew_wave_live import MS, NS, need, query, samples, sleep_until, stamp


def proof(ctx, rep, smoke):
    output = {}
    for scene in ("plain", "risk")[:: -1 if rep else 1]:
        page = ctx[0]("shelf", op="clock", **plan.settings(scene, 30))
        output[scene] = {
            "sale": page,
            "cart": [
                query(ctx, "cart", [k])[0] for k in plan.SKUS[:: -1 if rep else 1]
            ],
        }
        need(stamp() < page["base"] * 1000 + 30000)
    return output


def change(ctx, scene, start):
    sleep_until((start + 260) * MS)
    begin = NS()
    event = ctx[0]("shelf", op="gather", active=scene == "add")
    return [begin, NS(), event]


def trial(ctx, desks, pool, scene, fmt, method, rep):
    faces = dict(zip(plan.FACES, desks, strict=True))
    arrivals = design.schedule(scene, rep)
    keys = list(arrivals)
    with tempfile.TemporaryDirectory() as name:
        db = Path(name)

        def update(k, op, **kw):
            return watch.update(db / k, op, **kw)

        def row(k, value, at):
            return [
                {
                    "shop": "demo",
                    "zone": plan.ZONE,
                    "at": at,
                    "items": [{"sku": k, "price": value, "available": True}],
                }
            ]

        enrolled = stamp()
        for k in keys:
            prefs = [{"sku": k, "goal": "save", "cap": 100000, "minimum": 1000}]
            need(
                update(
                    k,
                    "enroll",
                    rows=row(k, 101000, enrolled),
                    prefs=prefs,
                    consent=True,
                )
                == {"count": 1}
            )
        need(update("OW-G", "revoke", sku="OW-G") == {"revoked": True})
        revoked = stamp()
        page = ctx[0](
            "shelf",
            op="clock",
            **plan.settings("risk" if scene == "remove" else "plain", 2),
        )
        start = page["base"] * 1000
        deadline = start + 2000
        need(stamp() < start and all(s.state() == "blank" for s in desks))
        job = pool.submit(samples, desks, start)
        event = pool.submit(change, ctx, scene, start) if scene != "spread" else None
        sleep_until(start * MS)
        since = NS()
        current, ends, size = plan.feed.read(page, fmt, True)
        prices = watch.prices(current)
        candidates = {}
        for k in keys:
            need(ends[k] == deadline)
            update(k, "scan", rows=row(k, prices[k]["price"], current["at"]))
            pending = update(k, "pending")["items"]
            if pending:
                (candidates[k],) = pending
        ready = NS()
        calls = []
        decisions = {}
        issued = {}
        cache = {}
        batches = []
        waiting = list(candidates)
        until = start + 1000
        board = method in ("board", "full", "patch", "early")
        changed = None

        def lookup(products):
            q, values = query(ctx, "full", products)
            calls.append(q)
            for code, amount in values.items():
                cache[code] = (amount, len(calls) - 1)

        if board:
            lookup(list(plan.SKUS))
        while waiting and stamp() < until:
            at = start + arrivals[waiting[0]] + (60 if method == "wait" else 0)
            if method == "early" and arrivals[waiting[0]] > 0 and changed is None:
                changed = event.result()
                lookup(list(plan.SKUS))
            sleep_until(min(at, until) * MS)
            if stamp() >= until:
                break
            pick = NS()
            chunk = [k for k in waiting if (start + arrivals[k]) * MS <= pick]
            need(chunk)
            if method == "one":
                chunk = chunk[:1]
            del waiting[: len(chunk)]
            batches.append([pick, chunk])
            if not board:
                lookup(chunk)
            elif (
                method in ("full", "patch")
                and arrivals[chunk[0]] > 0
                and changed is None
            ):
                changed = event.result()
                lookup(list(plan.SKUS) if method == "full" else changed[2]["changes"])
            for k in chunk:
                total, index = cache[k]
                q = calls[index]
                if stamp() + 1000 >= deadline:
                    break
                cand = candidates[k]
                need(update(k, "pending")["items"] == [cand])
                payload = {key: value for key, value in cand.items() if key != "price"}
                payload.update(
                    available=total is not None, total=total, observed_ms=q["end"] // MS
                )
                before = NS()
                if before // MS + 1000 >= deadline:
                    break
                outcome = update(k, "confirm", quote=payload)
                after = NS()
                decisions[k] = [before, after, outcome["confirmed"], index]
                if outcome["confirmed"] and k in faces and stamp() + 1000 < deadline:
                    need(outcome["price"] == plan.PRICES[k] + 4000)
                    opened = NS()
                    tag = faces[k].send(k, 760)
                    issued[k] = [opened, NS(), tag]
        finish = NS()
        frames = job.result()
        need(all(s.state() == "blank" for s in desks))
        print(
            scene,
            fmt,
            method,
            len(calls),
            len(decisions),
            list(issued),
            file=sys.stderr,
            flush=True,
        )
        return {
            "scene": scene,
            "format": fmt,
            "method": method,
            "sale": page,
            "enrolled": enrolled,
            "revoked": revoked,
            "since": since,
            "bytes": size,
            "waiting": list(candidates),
            "ready": ready,
            "calls": calls,
            "batches": batches,
            "change": event.result() if event else None,
            "decisions": decisions,
            "issued": issued,
            "finish": finish,
            "frames": frames,
        }


def main(mode):
    need(mode in ("first", "repeat"))
    extension = (
        Path(__file__)
        .with_name("catch_renew_gather.php")
        .read_text()
        .removeprefix("<?php")
    )
    with (
        patch.object(live, "EXPAND", live.EXPAND + extension),
        patch.object(live, "benchmark", proof),
        patch.object(live, "trial", trial),
        patch.object(
            live,
            "ThreadPoolExecutor",
            lambda max_workers: ThreadPoolExecutor(max_workers=2),
        ),
        patch.object(plan, "matrix", design.matrix),
    ):
        live.main(mode)


if __name__ == "__main__":
    main(sys.argv[1])

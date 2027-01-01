"""One common WooCommerce clock, real reservation expiries and isolated displays."""

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_choice as watch

from . import catch_renew_rechecktime_cases as d
from . import catch_renew_wave_live as base
from .catch_renew_wave_live import (
    HERE,
    MS,
    NS,
    lab,
    nd,
    need,
    query,
    sleep_until,
    stamp,
)

ZONE = "04524"


def capture(screens, base_ms, begin):
    pixels = []
    for i in range((93 - begin) * 40 + 1):
        sleep_until((base_ms + 1000 * begin + 25 * i) * MS)
        pixels.append([[NS(), screen.state()] for screen in screens])
    return pixels


def action(ask, origin, t, k, release):
    at = origin + t * 1000 + 50
    sleep_until((at - 430) * MS)
    return ask("shelf", op="timerAction", after=at, sku=k, release=release)


def price_row(quote):
    return {
        "shop": "demo",
        "zone": ZONE,
        "at": quote["result"]["at"],
        "items": [
            {"sku": k, "price": sum(v[:3]), "available": v[3] > v[4]}
            for k, v in quote["result"]["rows"].items()
        ],
    }


def run(ctx, desks, root, rep):
    ask = ctx[0]
    lanes = []
    schedule = d.LANES[:: -1 if rep else 1]
    setup = ask(
        "shelf",
        op="prepareTimer",
        prices=dict.fromkeys(d.SKUS, 97000),
        rates={ZONE: 4000, "63122": 4001},
        reserve=None,
        out=None,
        extra="",
    )
    initial = query(ctx, "full", list(d.SKUS))[0]
    verify = [query(ctx, "cart", [k])[0] for k in d.SKUS]
    prefs = [{"sku": k, "goal": "save", "cap": 100000, "minimum": 1000} for k in d.SKUS]
    for i, (fmt, m) in enumerate(schedule):
        db = root / str(i)
        need(
            watch.update(
                db, "enroll", rows=[price_row(initial)], prefs=prefs, consent=True
            )
            == {"count": 8}
        )
        joined = NS()
        need(watch.update(db, "revoke", sku="OW-G") == {"revoked": True})
        lanes.append(
            {
                "format": fmt,
                "method": m,
                "joined": joined,
                "revoked": NS(),
                "events": [],
            }
        )
    origin = (stamp() // 1000 + 2) * 1000
    begin = 38 if rep else 36
    holds = []
    for i, k in enumerate(d.SKUS):
        result = action(ask, origin, 4 * i, k, False)
        print(k, result["until"] - origin, file=sys.stderr, flush=True)
        need(result["until"] == origin + (60 + 4 * i) * 1000)
        holds.append(result)
    sale = ask("shelf", op="timerSale")
    blocked = [query(ctx, "cart", [k])[0] for k in d.SKUS]
    start = origin + 1000 * begin
    board = d.announce(sale, start)
    need(stamp() < start and all(s.state() == "blank" for s in desks))
    used = [set() for x in desks]
    tick = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        frames = pool.submit(capture, desks, origin, begin)
        sleep_until(start * MS)
        deadlines = []
        for i, lane in enumerate(lanes):
            row, ends, n = d.prices.read(sale, lane["format"], True)
            row["at"] = start
            need(watch.update(root / str(i), "scan", rows=[row]) == {"count": 7})
            lane.update(size=n, opened=NS())
            deadlines.append(ends)
        for t in range(begin + 1, 91):
            signal = None
            if t in d.EVENTS:
                signal = action(ask, origin, t, *d.EVENTS[t])
            ms = origin + 1000 * t
            sleep_until((ms + 110) * MS)
            key = signal["sku"] if signal else None
            asks = [
                d.due(
                    lane["method"], t, begin, origin, deadlines[i], board, key, used[i]
                )
                for i, lane in enumerate(lanes)
            ]
            available = [k for k in d.SKUS if ms < sale["catalog"][k]["until"]]
            shared, values = query(ctx, "full", available)
            checks = {k for group in asks for k in group if values[k] is not None}
            if t in d.PROOF:
                checks.add(d.PROOF[t])
            carts = {k: query(ctx, "cart", [k])[0] for k in sorted(checks)}
            issued = []
            for i, group in enumerate(asks):
                if not group:
                    continue
                db = root / str(i)
                lane = lanes[i]
                rec = {"slot": t, "keys": group, "at": NS(), "decisions": []}
                lane["events"].append(rec)
                for sku in group:
                    if values[sku] is None:
                        continue
                    cart = carts[sku]
                    bill = cart["result"]
                    (item,) = [
                        v
                        for v in watch.update(db, "pending")["items"]
                        if v["sku"] == sku
                    ]
                    fields = {k: v for k, v in item.items() if k != "price"}
                    fields.update(
                        total=bill.get("total"),
                        available=bill["status"] == 201,
                        observed_ms=cart["end"] // MS,
                    )
                    result = watch.update(db, "confirm", quote=fields)
                    need(not watch.update(db, "confirm", quote=fields)["confirmed"])
                    outcome = {"sku": sku, "at": NS(), "ok": result["confirmed"]}
                    rec["decisions"].append(outcome)
                    used[i].add(sku)
                    if result["confirmed"] and stamp() + 1000 < deadlines[i][sku]:
                        before = NS()
                        tag = desks[i].send(sku, 760)
                        outcome["issue"] = [before, NS(), tag]
                        issued.append([i, sku])
            elapsed = stamp() - ms
            tick.append(
                {
                    "t": t,
                    "signal": signal,
                    "shared": shared,
                    "carts": carts,
                    "finish": NS(),
                }
            )
            if signal or checks or t % 10 == 0:
                print(
                    t, elapsed, len(issued), sorted(checks), file=sys.stderr, flush=True
                )
        samples = frames.result()
    need(all(s.state() == "blank" for s in desks))
    return {
        "setup": setup,
        "initial": initial,
        "verify": verify,
        "origin": origin,
        "holds": holds,
        "sale": sale,
        "blocked": blocked,
        "begin": begin,
        "board": board,
        "lanes": lanes,
        "ticks": tick,
        "frames": samples,
    }


def study(root, mode):
    with ExitStack() as stack:
        ctx = stack.enter_context(lab.service(root))
        _, meta, _, _, log = ctx
        old = nd.child

        def prepared(args, env):
            if Path(args[0]).name == "dunst":
                subprocess.run(
                    ["/usr/bin/fc-list"],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    timeout=12,
                    check=True,
                )
            return old(args, env)

        with patch.object(nd, "child", prepared):
            desks = [stack.enter_context(nd.desktop()) for _ in d.LANES]
        with patch.object(base.plan, "FACES", d.SKUS):
            meta.update(base.templates(desks))
        directory = stack.enter_context(tempfile.TemporaryDirectory())
        print("ready", mode, file=sys.stderr, flush=True)
        meta.update(run(ctx, desks, Path(directory), mode == "repeat"))
        meta["metrics"] = [json.loads(x) for x in log.read_text().splitlines()]
    return meta


if __name__ == "__main__":
    original = Path.read_text

    def custom(path, *a, **kw):
        if path == HERE / "catch_renew_clock.php":
            path = HERE / "catch_renew_rechecktime.php"
        return original(path, *a, **kw)

    with patch.object(Path, "read_text", custom), patch.object(base, "study", study):
        base.main(sys.argv[1])

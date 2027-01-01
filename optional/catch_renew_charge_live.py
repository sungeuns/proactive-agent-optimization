"""Isolated merchant fee, ten paired devices and private notification sessions."""

import base64
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_choice as watch
from tools.offerwatch_renew_charge_settle import settle

from . import catch_renew_charge_cases as plan
from . import catch_renew_clock_live as clock
from .catch_renew_reprice_live import (
    MS,
    NS,
    lab,
    nd,
    need,
    observation,
    sleep_until,
    stamp,
)


def templates(screens):
    sample = screens[0]
    tags = {sample.stable(): "blank"}
    images = {"blank": base64.b64encode(zlib.compress(sample.pixels())).decode()}
    for k in plan.TARGETS:
        for amount in [99000, 99001, 99500, 100000] if k == "OW-F" else [99000]:
            label = f"{k}/{amount}"
            nd.PANEL[label] = (f"OfferWatch   /   {k}", f"배송비 포함 {amount:,}원")
            hint = sample.send(label)
            key = sample.stable(next(iter(tags)))
            need(key not in tags)
            tags[key] = label
            images[label] = base64.b64encode(zlib.compress(sample.pixels())).decode()
            sample.close(hint)
            need(sample.stable() == next(iter(tags)))
    for s in screens:
        s.templates = tags
        need(s.state() == "blank")
    return {"images": images, "templates": tags}


def case(ctx, desk, scene, j, reverse):
    first, last = plan.stage(scene, True), plan.stage(scene, False)
    _, old, current, actual, _ = plan.ALL[scene]
    ask = ctx[0]

    def publish(args):
        data = ask("shelf", op="clock", **args)
        data["fee_revision"] = ask("shelf", op="revision")["revision"]
        return data

    def record(n):
        return ask("shelf", op="fee", fee=n)

    def quote(k):
        return observation(ctx, k, plan.old.ZONE)

    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        lanes = []
        streams = []
        initial = record(0)
        signup = publish(first)
        prefs = [
            {"sku": k, "cap": 100000, "minimum": 1000, "goal": "save"}
            for k in plan.old.SKUS
        ]
        for i in range(len(desk)):
            fmt, method = plan.arm(i, j, reverse)
            db = temp / str(i)
            row, _, size = plan.read(signup, fmt, method, None)
            need(
                watch.update(db, "enroll", rows=[row], prefs=prefs, consent=True)
                == {"count": 8}
            )
            lanes.append(
                {
                    "format": fmt,
                    "method": method,
                    "bytes": size,
                    "joined": stamp(),
                    "turns": [],
                }
            )
            streams.append(stack.enter_context(clock.connection(db)))
        notice = record(old)
        refresh = record(current) if old != current else None
        for i, r in enumerate(lanes):
            need(watch.update(temp / str(i), "revoke", sku="OW-G") == {"revoked": True})
            r["withdrawn"] = stamp()
        sale = publish(last)
        drift = record(actual) if actual != current else None
        start = sale["base"] * 1000
        proof = {k: quote(k) for k in ("OW-A", "OW-B", "OW-C", "OW-F")}
        print(
            "preparation slack",
            start - stamp(),
            [d.state() for d in desk],
            file=sys.stderr,
            flush=True,
        )
        need(stamp() < start and all(d.state() == "blank" for d in desk))
        used = [set() for d in desk]
        cutoffs = []
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        job = pool.submit(clock.samples, desk, start)
        sleep_until(start * MS)
        for i, r in enumerate(lanes):
            row, ends, size = plan.read(sale, r["format"], r["method"], notice)
            batch = [row]
            r["bytes"] += size
            cutoffs.append(ends)
            watch.update(temp / str(i), "scan", rows=batch)
            r["ready"] = NS()
            r["pending"] = [p["sku"] for p in streams[i]()]
        for turn in range(3):
            sleep_until((start + 100 + 2000 * turn) * MS)
            for i, r in enumerate(lanes):
                pending = streams[i]()
                now = NS()
                ends = cutoffs[i]
                candidates = [
                    p
                    for p in pending
                    if p["sku"] not in used[i] and ends[p["sku"]] > now // MS + 1000
                ]
                rec = {"at": now}
                r["turns"].append(rec)
                if not candidates:
                    continue
                c = min(candidates, key=lambda x: (ends[x["sku"]] or 0, x["sku"]))
                k = c["sku"]
                used[i].add(k)
                rec["sku"] = k
                rec["cart"] = quote(k)
                bill = rec["cart"][2]["bill"]
                expiry = sale["catalog"][k]["until"]
                again = streams[i]()
                need(c in again)
                payload = {a: b for a, b in c.items() if a != "price"}
                payload.update(
                    total=bill.get("total"),
                    observed_ms=rec["cart"][1] // MS,
                    available=bill["status"] == 201,
                )
                rec["after"] = NS()
                if stamp() + 1000 >= expiry:
                    continue
                allow = r["method"] in ("recheck", "both", "versioned")
                result = settle(
                    temp / str(i), payload, expiry, allow=allow, margin_ms=1000
                )
                rec["estimate"] = c["price"]
                rec["revised"] = result.get("revised", False)
                rec["ok"] = result["confirmed"]
                if result["confirmed"] and stamp() + 1000 < expiry:
                    label = f"{k}/{result['price']}"
                    before = NS()
                    hint = desk[i].send(label, 780)
                    rec["issued"] = [before, NS(), hint]
                    need(
                        not settle(temp / str(i), payload, expiry, allow=allow)[
                            "confirmed"
                        ]
                    )
        frames = job.result()
        need(all(s.state() == "blank" for s in desk))
        print(
            scene,
            [sum("issued" in t for t in r["turns"]) for r in lanes],
            file=sys.stderr,
            flush=True,
        )
        return {
            "scene": scene,
            "signup": signup,
            "initial": initial,
            "notice": notice,
            "refresh": refresh,
            "drift": drift,
            "sale": sale,
            "proof": proof,
            "lanes": lanes,
            "frames": frames,
        }


def main(mode):
    need(mode in ("first", "repeat"))
    mark = "'Synthetic packing',1,false"
    edge = lab.EDGE.read_text()
    anchor = "if ($input['op']==='close')"
    shelf = lab.SHELF.read_text()
    addition = (
        Path(__file__)
        .with_name("catch_renew_charge.php")
        .read_text()
        .removeprefix("<?php")
    )
    need(edge.count(mark) == shelf.count(anchor) == 1)
    with tempfile.TemporaryDirectory() as d:
        edge_file = Path(d) / "fee.php"
        file = Path(d) / "shelf.php"
        edge_file.write_text(
            edge.replace(
                mark, "'Synthetic packing',(int)get_option('charge_fee'),false"
            )
        )
        file.write_text(shelf.replace(anchor, addition + anchor))
        with (
            patch.object(lab, "EDGE", edge_file),
            patch.object(lab, "SHELF", file),
            patch.object(clock, "templates", templates),
            patch.object(clock, "case", case),
            patch.object(clock.plan, "SCENES", plan.ALL),
            patch.object(clock.plan, "GROUPS", plan.GROUPS),
        ):
            clock.main(mode)


if __name__ == "__main__":
    main(sys.argv[1])

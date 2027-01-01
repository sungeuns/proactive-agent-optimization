"""Local WooCommerce lab. Compress the days, then measure the actual alert deadline."""

import hashlib
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_usual as usual
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_reprice_live as store
from . import catch_renew_usual_guard_cases as plan
from .catch_renew_reprice_live import (
    MS,
    NS,
    OTHER,
    SKUS,
    ZONE,
    link,
    need,
    observation,
    sleep_until,
    stamp,
)


def price(obs):
    return obs[2]["bill"]["total"]


def run(ctx, desk, pool, sku, mode, number, rep):
    def change(add, extra):
        return ctx[0](
            "shelf", op="rp_edit", sku=sku, area=ZONE, add=add, notify=ZONE, extra=extra
        )

    base = {k: observation(ctx, k) for k in SKUS}
    with ExitStack() as stack:
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        people = store.enroll(pool, stack, home, base, mode, sku)
        days = []
        probes = []
        for idx, extra in enumerate(plan.FEES[mode]):
            on = change(True, extra)
            quote = observation(ctx, sku)
            need(price(quote) == 100000 + extra)
            check = observation(ctx, sku)
            if check:
                probes.append(price(check))
            other = observation(ctx, sku, OTHER) if idx == 6 else None
            off = change(False, extra)
            days.append(
                {"on": on, "quote": quote, "check": check, "other": other, "off": off}
            )
        past = plan.report(mode, [price(d["quote"]) for d in days])
        now = observation(ctx, sku)
        edit = change(True, 1) if mode == "late" else None
        proof = observation(ctx, sku)
        need(price(proof) == 100000 + int(mode == "late"))
        start = stamp() + 170
        expiry = start + 4000
        previous = days[-1]["quote"] if past[-1] is not None else None
        data = store.offer(sku, previous, now, expiry)
        inputs = []
        for i in range(10):
            fmt, kind = plan.order(i, number, rep)
            packet = usual.publish(data, fmt, "third", past) + plan.marker(kind, past)
            inputs.append(
                {
                    "screen": i,
                    "format": fmt,
                    "method": kind,
                    "packet": packet,
                    "bytes": len(packet),
                    "sha": hashlib.sha256(packet).hexdigest(),
                    "issued": None,
                    "cart": None,
                    "again": None,
                    "timeout": None,
                }
            )

        def handle(r):
            i = r["screen"]
            (_, path), agent = people[i]
            r["start"] = NS()
            wire = r.pop("packet")
            packet, extra = (
                (wire[:-1], wire[-1:])
                if r["method"].startswith("hint")
                else (wire, b"")
            )
            rows, facts = usual.receive(packet, r["format"], "third")
            verdict = usual.evaluate(*usual.totals(rows), "third", facts, 100000, 5000)
            r["verdict"] = verdict
            r["read"] = []
            link.update(path, link.csv(rows))
            r["published"] = NS()
            r["woke"] = agent.wake(max(0, (start + 2550 - stamp()) / 1000))
            r["at"] = NS()
            checks = agent.items()
            r["items"] = checks
            if (
                not r["woke"]
                or not checks
                or verdict != "candidate"
                or stamp() >= start + 2550
            ):
                return
            (item,) = checks
            need(
                item["sku"] == sku and item["revision"] == 3 and item["until"] == expiry
            )
            review = plan.corroborate(r["method"], extra, probes, *usual.totals(rows))
            r["read"] = review["read"]
            if not review["verified"]:
                r["verdict"] = "unverified"
                return
            r["cart"] = observation(ctx, sku)
            bill = r["cart"][2]["bill"]
            r["again"] = agent.items()
            at = NS()
            if (
                r["again"] == checks
                and bill["status"] == 201
                and bill["total"] == item["total"] == 100000
                and link.proof(*rows, 100000, 1, at // MS, consent=True)
                and at // MS < start + 2550
            ):
                ms = duration(expiry, at // MS)
                need(ms)
                r["timeout"] = ms
                hint = desk[i].send(sku, ms)
                r["issued"] = [at, NS(), hint]

        need(stamp() < start and all(d.state() == "blank" for d in desk))
        sleep_until(start * MS)
        work = [pool.submit(handle, r) for r in inputs]
        frames = []
        for j in range(166):
            sleep_until((start + 25 * j) * MS)
            frames.append([[NS(), d.state()] for d in desk])
        for w in work:
            w.result()
        need(all(d.state() == "blank" for d in desk))
        reset = change(False, 1) if edit else None
        print(
            mode,
            sku,
            "calls",
            sum(bool(r["issued"]) for r in inputs),
            flush=True,
            file=sys.stderr,
        )
        return {
            "scene": mode,
            "sku": sku,
            "start": start,
            "base": base,
            "days": days,
            "now": now,
            "edit": edit,
            "proof": proof,
            "reset": reset,
            "lanes": inputs,
            "frames": frames,
        }


if __name__ == "__main__":
    with patch.multiple(store, TESTS=plan.CASES, LANES=plan.LANES, run=run):
        store.main(sys.argv[1])

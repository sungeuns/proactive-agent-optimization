"""Replay measured public signals and rechecks locally, without reading the wall clock."""

import argparse
import json

from . import offerwatch_renew_sift as hints
from . import offerwatch_renew_watchlist as wire
from .offerwatch_renew_watchlist_agent import candidates

CASES = ("both", "over", "restock", "cancel")
LANES = ("fixed", "any", "id", "html", "json")
CAP = 100000


def recheck(read, origin, watch):
    sent, received, _, at, items, _ = read
    wire.fresh(sent / 1000, at, received / 1000)
    _, products = wire.decode(json.dumps({"v": 1, "at": at, "items": items}).encode())
    wire.require(
        all(v.start <= at < v.end and v.live == v.sale for v in products.values())
    )
    item = products.get(watch["id"])
    confirmed = bool(list(candidates(products, at, [watch], received / 1000)))
    if confirmed:
        reason = "eligible"
    elif item is None:
        reason = "target_absent"
    elif not item.stock:
        reason = "sold_out"
    elif item.total > watch["cap"]:
        reason = "over_budget"
    else:
        wire.require(item.sku == watch["sku"] and received >= 1000 * item.end - 550)
        reason = "too_late"
    return {
        "received_ms": received - origin,
        "total_krw": item.total if item else None,
        "confirmed": confirmed,
        "reason": reason,
    }


def lane(kind, trace, origin):
    watch = {
        "id": 10,
        "sku": "CL-01",
        "cap": CAP,
        "base": 125000,
        "added": trace["enrolled"] / 1000,
        "until": trace["enrolled"] / 1000 + 86400,
    }
    local = {watch["id"]: (watch["sku"], watch["cap"])}
    event_id = None
    for seq, (at, text) in enumerate(trace["events"], 1):
        hit = hints.match(kind, text.encode("ascii"), seq, local)
        if hit and event_id is None:
            wire.require(at <= trace["reads"][0][0])
            event_id = seq
    wire.require((kind == "fixed") == (event_id is None))
    wire.require(len(trace["reads"]) == (2 if kind == "fixed" else 1))
    reads = [recheck(q, origin, watch) for q in trace["reads"]]
    submitted = trace["submitted_ms"]
    wire.require(sum(r["confirmed"] for r in reads) == int(submitted is not None))
    # The screen interval was measured by the lab, separately from the local decision.
    screen = trace["screen_ms"]
    if screen:
        wire.require(submitted is not None and 0 <= screen[0] <= screen[1] < 3000)
    return {
        "event_id": event_id,
        "rechecks": reads,
        "submitted_ms": submitted,
        "screen_ms": screen,
        "shown": bool(screen and screen[1] - screen[0] >= 300),
    }


def replay(samples, selection=None):
    results = {}
    for name in (selection,) if selection else CASES:
        case = samples[name]
        results[name] = {
            "cancelled_ms": case["cancelled_ms"],
            "strategies": {k: lane(k, case["logs"][k], case["origin"]) for k in LANES},
        }
    return {
        "version": 1,
        "offline": True,
        "sku": "CL-01",
        "budget_krw": CAP,
        "clock": "ms_from_scheduled_sale_start",
        "scheduled_end_ms": 3000,
        "cases": results,
    }


def main(raw):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["demo"])
    parser.add_argument("case", nargs="?", choices=CASES)
    args = parser.parse_args()
    print(json.dumps(replay(json.loads(raw), args.case), separators=(",", ":")))

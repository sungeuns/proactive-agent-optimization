"""One isolated process per competing agent. IPC carries no user information."""

import json
import sys
from pathlib import Path

from tools import offerwatch_renew_onecheck as shared
from tools import offerwatch_renew_onecheck_offer as offers

from .catch_renew_wave_live import MS, NS, need, query, sleep_until


def compete(ctx, data):
    db = Path(data["db"])
    file = Path(data["file"])
    sku = data["sku"]
    method = data["method"]
    price = offers.read(data["raw"], data["format"])
    need(price == {"unit": 96000, "until": data["until"], "event": data["event"]})
    event = {"sku": "any", "revision": "r" + str(data["revision"])}.get(
        method, price["event"]
    )
    key = {"sku": sku, "event": event}
    reply = {"parsed": NS(), "key": event}
    sleep_until(data["start"])
    reply["wake"] = NS()
    ticket = shared.lease.ticket(file, sku)
    if not ticket:
        reply["result"] = "hold"
        return reply

    def claim():
        start = NS()
        ans = shared.request(
            db, file, {**key, "op": "claim", "receivedAt": ticket[1], "ttl": 4000}
        )
        reply["claim"] = [start, NS(), ans["state"]]
        return ans

    if method not in ("all", "late"):
        job = claim()
        if job["state"] != "owner":
            reply["result"] = job["state"]
            return reply
    cart = query(ctx, "cart", [sku])[0]
    reply["cart"] = cart
    amount = cart["result"].get("total")
    ok = amount is not None and amount <= 100000 and data["previous"] - amount >= 1000
    if method == "all":
        reply["result"] = "won" if ok else "rejected"
    else:
        if method == "late":
            job = claim()
            if job["state"] != "owner":
                reply["result"] = job["state"]
                return reply
        reply["result"] = shared.request(
            db,
            file,
            {
                **key,
                "op": "resolve",
                "token": job["token"],
                "verdict": "accept" if ok else "reject",
            },
        )["state"]
    if reply["result"] == "won":
        need(
            shared.lease._current(file, sku) == ticket
            and NS() // MS + 1000 < price["until"]
        )
    return reply


def main():
    ctx = (None, None, *json.loads(sys.stdin.readline()))
    print("ready", flush=True)
    for text in sys.stdin:
        result = compete(ctx, json.loads(text))
        result["returned"] = NS()
        print(json.dumps(result, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()

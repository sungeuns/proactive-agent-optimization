"""Disposable worker using only the isolated demo's private store and D-Bus."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from tools import offerwatch_renew_onecheck_offer as offer
from tools import offerwatch_renew_queueonce as queue

from .catch_renew_wave_live import MS, NS, nd, need, query


def emit(row, exit_code=0):
    row["end"] = NS()
    print(json.dumps(row, separators=(",", ":")), flush=True)
    os._exit(exit_code)


def worker(command):
    import dbus

    method = command["method"]
    role = command["role"]
    scene = command["scene"]
    dedicated = method == "queue"
    file = Path(command["path"])
    db = file.with_suffix(".db")
    sku = command["sku"]
    key = {"sku": sku, "event": command["event"]}
    expected = tuple(command["binding"])
    ctx = (None, None, *command["ctx"])
    job = {"role": role, "first": NS()}

    def settle(op, token, accept):
        result = queue.request(
            db,
            file,
            {
                **key,
                "op": op,
                "token": token,
                "verdict": "accept" if accept else "reject",
            },
        )
        return result["state"]

    def verify():
        q = query(ctx, "cart", [sku])[0]
        job["cart"] = q
        return q["result"].get("total") in (99000, 100000)

    def attempt():
        if (
            queue.lease._current(file, sku) != expected
            or NS() // MS + 550 >= expected[3]
        ):
            emit(job)
        address = command["bus"]
        need(address.startswith("unix:path=/tmp/"))
        bus = dbus.bus.BusConnection(address)
        api = dbus.Interface(
            bus.get_object(nd.SERVICE, "/org/freedesktop/Notifications"), nd.SERVICE
        )
        total = job.get("cart", {}).get("result", {}).get("total", 100000)
        need(total in (99000, 100000))
        nd.PANEL[sku] = (f"OfferWatch   /   {sku}", f"배송비 포함 {total:,}원")
        job["amount"] = total
        screen = SimpleNamespace(notify=api, check=lambda: None)
        now = NS()
        duration = min(755, expected[3] - now // MS - 25)
        if duration < 510 or queue.lease._current(file, sku) != expected:
            emit(job)
        ident = nd.Screen.send(screen, sku, duration)
        job["issue"] = [now, NS(), ident, duration]
        if scene == "after" and role != "retry":
            emit(job, 74)
        emit(job)

    if role == "stage":
        raw = offer.read(command["raw"], command["format"])
        need(raw == {"event": key["event"], "until": expected[3], "unit": 96000})
        engine = queue if dedicated else queue.gate
        claim = engine.request(
            db, file, {**key, "op": "claim", "ttl": 8000, "receivedAt": expected[1]}
        )
        need(claim["state"] == "owner" and verify())
        job["decision"] = engine.request(
            db,
            file,
            {**key, "op": "resolve", "token": claim["token"], "verdict": "accept"},
        )["state"]
        need(job["decision"] == ("queued" if dedicated else "won"))
        job["recorded"] = NS()
        if scene not in ("normal", "after"):
            emit(job, 73)
        if dedicated:
            emit(job)
        attempt()
    if dedicated:
        pending = queue.request(db, file, {"op": "list"})
        job["pending"] = pending
        if key not in pending.get("items", []):
            emit(job)
        grant = queue.request(
            db,
            file,
            {
                **key,
                "op": "take",
                "ttl": 500 if role == "render" and scene == "take" else 5000,
            },
        )
        job["grant"] = grant["state"]
        if grant["state"] != "owner":
            emit(job)
        if role == "render" and scene == "take":
            job["expires"] = grant["until"]
            emit(job, 75)
        accepted = verify()
        job["decision"] = settle("finish", grant["token"], accepted)
        job["recorded"] = NS()
        if job["decision"] != "won":
            emit(job)
        if scene == "spent" and role == "render":
            emit(job, 76)
        attempt()
    need(role == "retry" and method in ("repeat", "fresh"))
    if queue.lease.ticket(file, sku) == expected and (method == "repeat" or verify()):
        attempt()
    emit(job)


if __name__ == "__main__":
    worker(json.load(sys.stdin))

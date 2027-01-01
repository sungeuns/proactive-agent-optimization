"""Opt-in public price collector -> local device -> MCP -> fresh cart -> desktop."""

import hashlib
import socket
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_pool as agent
from tools import offerwatch_renew_pool_frame as packet
from tools import offerwatch_renew_reprice as link

from . import catch_renew_mirror_cases as plan
from . import catch_renew_mirror_http as mirror
from . import catch_renew_reprice_live as store
from .catch_renew_reprice_live import MS, NS, need, observation, sleep_until, stamp


def run(ctx, desk, pool, sku, mode, number, rep):
    if mode == "silent":
        mode = "gap"  # second smoke case
    ask = ctx[0]

    def edit(add, extra):
        return ask(
            "shelf",
            op="rp_edit",
            sku=sku,
            area=store.ZONE,
            add=add,
            notify=store.ZONE,
            extra=extra,
        )

    def quote(extra):
        receipt = observation(ctx, sku)
        need(receipt[2]["bill"]["total"] == plan.LOW + extra)
        return receipt

    base = {k: observation(ctx, k) for k in store.SKUS}
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        users = store.enroll(pool, stack, folder, base, mode, sku)
        joined = NS()
        watches = plan.watches(joined, sku if mode == "withdraw" else None)
        users_by_key = {}
        lanes = []
        for i in range(len(desk)):
            fmt, method = plan.order(i, number, rep)
            tx, rx = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            stack.enter_context(tx)
            stack.enter_context(rx)
            rx.settimeout(15)
            r = {
                "method": method,
                "format": fmt,
                "screen": i,
                "received": [],
                "candidate": None,
                "file": None,
                "items": None,
                "at": None,
                "woke": False,
                "cart": None,
                "again": None,
                "issued": None,
            }
            users_by_key[method, fmt] = (tx, rx)
            lanes.append(r)
        sent = {}

        def forward(method, fmt, at, snapshots):
            key = (method, fmt)
            tx = users_by_key[key][0]
            for snapshot in snapshots:
                raw = packet.encode(sent.get(key), snapshot)
                need(tx.send(raw) == len(raw))
                sent[key] = snapshot

        def handle(r):
            i = r["screen"]
            rx = users_by_key[r["method"], r["format"]][1]
            (_, path), host = users[i]
            snapshot = None
            history = {}
            state = {}
            while raw := rx.recv(2048):
                at = NS()
                snapshot = packet.decode(snapshot, raw)
                if history:
                    sleep_until((state["at"] + 1) * MS)
                when = stamp()
                state, hits = agent.consume(snapshot, watches, state, when)
                rev = snapshot["revision"]
                history[rev] = (when, snapshot)
                r["received"].append(
                    [at, when, rev, len(raw), hashlib.sha256(raw).hexdigest()]
                )
                if not hits:
                    continue
                need(len(hits) == 1 and r["candidate"] is None)
                match = hits[0]
                r["candidate"] = [NS(), match]
                expiry = snapshot["products"][store.SKUS.index(match)]["until"]
                deadline = expiry - 1450
                if stamp() >= deadline:
                    continue
                data = plan.evidence(match, history)
                csv = link.csv(data)
                link.update(path, csv)
                r["file"] = [NS(), hashlib.sha256(csv).hexdigest()]
                r["woke"] = host.wake(max(0, (deadline - stamp()) / 1000))
                r["items"] = host.items()
                r["at"] = NS()
                if not r["woke"] or not r["items"] or stamp() >= deadline:
                    continue
                (item,) = r["items"]
                need(
                    item
                    == {"sku": match, "total": 100000, "revision": 3, "until": expiry}
                )
                r["cart"] = observation(ctx, match)
                r["again"] = host.items()
                bill = r["cart"][2]["bill"]
                if (
                    r["again"] == r["items"]
                    and bill["status"] == 201
                    and bill["total"] == item["total"]
                    and link.proof(*data, 100000, 1, stamp(), consent=True)
                ):
                    now = NS()
                    if now // MS < deadline:
                        hint = desk[i].send(match, 1190)
                        r["issued"] = [now, NS(), hint]

        jobs = [pool.submit(handle, r) for r in lanes]
        with mirror.origin() as server:
            first = NS() + 180 * MS
            offset = 6 if rep else 0
            server.start(first, offset, rep, plan.CUT.get(mode, 0), forward)
            extra = 0 if mode == "flat" else 5000
            up = edit(True, extra)
            high = quote(extra)
            rise = server.publish(sku, plan.LOW + extra, 0)
            sleep_until(rise[1] + 1100 * MS)
            clear = edit(False, extra)
            low = quote(0)
            surprise = edit(True, 1) if mode == "fee" else None
            proof = quote(int(mode == "fee"))
            need(all(d.state() == "blank" for d in desk))
            start = stamp() + 35
            sleep_until(start * MS)
            sale = server.publish(sku, plan.LOW, start + 4000)
            frames = []
            for j in range(166):
                sleep_until((start + 25 * j) * MS)
                frames.append([[NS(), d.state()] for d in desk])
            receipt = server.stop()
        for tx, _ in users_by_key.values():
            tx.shutdown(socket.SHUT_WR)
        for job in jobs:
            job.result()
        need(all(d.state() == "blank" for d in desk))
        reset = edit(False, 1) if surprise else None
        print(
            mode,
            sku,
            "issued",
            sum(bool(r["issued"]) for r in lanes),
            file=sys.stderr,
            flush=True,
        )
        return {
            "sku": sku,
            "scene": mode,
            "base": base,
            "joined": joined,
            "first": first,
            "up": up,
            "high": high,
            "rise": rise,
            "clear": clear,
            "low": low,
            "surprise": surprise,
            "proof": proof,
            "start": start,
            "sale": sale,
            "http": receipt,
            "frames": frames,
            "lanes": lanes,
            "reset": reset,
        }


if __name__ == "__main__":
    with patch.object(store, "run", run), patch.object(store, "TESTS", plan.TESTS):
        store.main(sys.argv[1])

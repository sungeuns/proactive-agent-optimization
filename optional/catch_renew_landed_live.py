"""Woo delivery history and fresh Python clients with a saved local anchor."""

import json
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_landed as protocol

from . import catch_renew_landed_cases as fixed
from . import catch_renew_landed_store as shop

b, need, now = shop.b, shop.need, shop.now
ARM = protocol.MODES
MEM = Path("/tmp/landed.json")


def client(op):
    import socket

    need(Path.cwd() == Path("/lab") and [s for _, s in socket.if_nameindex()] == ["lo"])
    args = json.loads(sys.stdin.buffer.read(2**20))
    if op == "remember":
        records = []
        for g, first in enumerate(args):
            protocol.validate([first])
            records.append([fixed.address(g), first, fixed.CAP])
        MEM.write_bytes(b.wire.encode(records))
        print(len(records))
    else:
        saved = json.loads(MEM.read_bytes())
        rev, t, at, data = args
        print(
            protocol.pack(
                [
                    protocol.resume(key, first, rev, t, docs, cap, at)
                    for (key, first, cap), docs in zip(saved, data, strict=True)
                ]
            )
        )


def launch(op, packet):
    r = subprocess.run(
        [sys.executable, "-B", "-m", "optional.catch_renew_landed_live", op],
        input=b.wire.encode(packet),
        timeout=5,
        check=True,
        stdout=subprocess.PIPE,
    )
    return json.loads(r.stdout)


def reference(screen, blank, totals):
    def frame(sku, price):
        ref = b.show(screen, sku, price)
        token = b.lab.stable(screen, blank)
        screen.close(ref)
        need(b.lab.stable(screen, token) == blank)
        return token

    return {
        str(n): [frame(fixed.KEY, n), frame(fixed.KEY, n + 1), frame("WX-102", n)]
        for n in sorted(totals)
    }


def run(probe):
    b.bootstrap()
    with ExitStack() as stack:
        ask, phase, v, log = shop.fixture(stack)
        d = {
            "versions": ask("versions"),
            "seed": ask("headroom", op="seed"),
            "cases": [],
        }
        lanes = [str(g) + "-" + m for g in range(2) for m in ARM]
        screens = {k: stack.enter_context(b.lab.nd.desktop()) for k in lanes}
        blank = {k: s.snapshot() for k, s in screens.items()}
        need(len(set(blank.values())) == 1)
        d["blank"] = blank[lanes[0]]
        for k, screen in screens.items():
            ref = b.show(screen, fixed.KEY, 99000)
            token = b.lab.stable(screen, blank[k])
            screen.close(ref)
            need(b.lab.stable(screen, token) == blank[k])
        totals = set()
        for j in [1, 5, 12, 15] if probe else range(32):
            print("begin", j, flush=True)
            t = now()
            end = (t + 10500) // 1000 * 1000
            c = {
                "j": j,
                "start": t,
                "end": end,
                "regular": phase("regular", end, 65535),
                "deal": phase("deal", end),
                "steps": [],
            }
            for i, terms in enumerate(fixed.scenario(j)):
                point = {
                    "rev": 5 * j + i + 1,
                    "data": ask("headroom", op="landed", terms=terms),
                    "carts": [shop.guest(v, log, g) for g in range(2)],
                }
                c["steps"].append(point)
                if i == 0:
                    need(
                        launch("remember", [fixed.segment(point, g) for g in range(2)])
                        == 2
                    )
                    c["stopped"] = now()
                if i == 3:
                    docs = [
                        protocol.pages(
                            fixed.address(g), [fixed.segment(x, g) for x in c["steps"]]
                        )
                        for g in range(2)
                    ]
                    c["lengths"] = [
                        {m: len(raw.encode()) for m, raw in table.items()}
                        for table in docs
                    ]
                    c["wake"] = now()
                    c["decisions"] = launch(
                        "resume", [point["rev"], point["data"][1], c["wake"], docs]
                    )
                    c["resumed"] = now()
                    if j % 16 == 15:
                        c["revoked"] = now()
            ready = {}
            c["quotes"] = {}
            idx = j % len(lanes)
            for lane in lanes[idx:] + lanes[:idx]:
                marker, mode = lane.split("-")
                g = int(marker)
                if not c["decisions"][g][mode] or "revoked" in c:
                    continue
                row = c["quotes"][lane] = shop.guest(v, log, g)
                if row[3] == 200 and row[4][-1] <= fixed.CAP and now() < end - 1550:
                    ready[lane] = [fixed.KEY, *row[4]]
                    totals.add(row[4][-1])
            c["audit"] = [shop.guest(v, log, g) for g in range(2)]
            c["shown"] = now()
            need(c["shown"] < end - 1750)
            print("ready", j, len(ready), end - c["shown"], flush=True)
            c["frames"] = b.display(screens, blank, ready, end, j) if ready else {}
            b.wait(end - 85)
            need(
                all(s.snapshot() == blank[k] for k, s in screens.items())
                and now() < end
            )
            c["cleared"] = now()
            b.wait(end + 1080)
            c["post"] = phase("read", end)
            c["reset"] = ask("headroom", op="reset")
            d["cases"].append(c)
            (b.OUT / f"{j}.json").write_bytes(b.wire.encode(c))
        d["references"] = reference(screens[lanes[0]], d["blank"], totals)
        d["after"] = ask("orders")["count"]
        d["count"] = len(log.read_text().splitlines())
        (b.OUT / "trial.json").write_bytes(b.wire.encode(d))
        print("OK", d["count"], flush=True)


if __name__ == "__main__":
    if sys.argv[1:] in (["remember"], ["resume"]):
        client(sys.argv[1])
    else:
        need(sys.argv[1:] in ([], ["--probe"]))
        run(bool(sys.argv[1:]))

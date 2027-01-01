"""Exercise store-side regional exceptions using the same isolated guest checkout."""

import os
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_daybook_cases as plan
from . import catch_renew_daybook_fee_cases as fee
from . import catch_renew_daybook_live as live
from . import catch_renew_reprice_live as store
from .catch_renew_floor_live import HERE, lab, runtime, shop, wire
from .catch_renew_reprice_live import NS, ZONE, need, observation


def request(ctx, view):
    trace = []
    t = NS()
    before = store.lab.clock()
    status, doc = store.lab.request(
        ctx[2],
        ctx[3],
        {"X-OW-View": view},
        trace,
        0,
        "lab-quote",
        {"sku": "*", "zone": ZONE},
    )
    ns = store.lab.clock() - before
    need(status == 200 and doc["shop"] == "Demo" and len(doc["rows"]) == 12)
    return {"start": t, "end": NS(), "doc": doc, "ns": ns, "trace": trace}


def panels_for(ctx, rep):
    panels = []
    for j in range(8):
        target = "RP-04" if rep and j == 6 else "RP-12"
        p = {
            "update": ctx[0](
                "shelf",
                op="book_set",
                prices=plan.prices(j),
                history=j < 7,
                target=target,
            )
        }
        for kind in fee.order(j, rep):
            if kind == "cart":
                p["carts"] = {k: observation(ctx, k) for k in plan.SKUS}
            elif kind == "flag":
                p[kind] = request(ctx, kind)
                p["checks"] = {
                    row[0]: observation(ctx, row[0])
                    for row in p[kind]["doc"]["rows"]
                    if row[-1]
                }
            else:
                p[kind] = request(ctx, "daily" if kind == "all" else kind)
        panels.append(p)
        print("panel", j, flush=True, file=sys.stderr)
    return panels


def main(mode):
    need(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and HERE == Path("/lab/optional")
    )
    need(mode in ("first", "repeat"))
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    shelf = lab.SHELF.read_text()
    anchor = "if ($input['op']==='close')"

    def fragment(name):
        return "\n".join(
            (HERE / ("catch_renew_" + k + name + ".php"))
            .read_text()
            .removeprefix("<?php")
            for k in ("reprice", "daybook_fee")
        )

    edge = lab.EDGE.read_text()
    guard = "/^OW-[A-H]$/D"
    pos = "if ($path!=='lab-quote')"
    need(
        src.count(tag)
        == shelf.count(anchor)
        == edge.count(guard)
        == edge.count(pos)
        == 1
    )
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(lab, "EDGE", Path(tmp) / "edge.php"),
    ):
        lab.EDGE.write_text(
            edge.replace(guard, "/^RP-(0[1-9]|1[0-2])$/D").replace(
                pos, fragment("_rate") + pos
            )
        )
        for source, dest in [
            ("reprice_events", "events"),
            ("rateshift_hooks", "previous"),
        ]:
            (runtime.HERE / (dest + ".php")).write_bytes(
                (
                    Path("/lab/tools") / ("offerwatch_renew_" + source + ".php")
                ).read_bytes()
            )
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(anchor, fragment("") + anchor)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        with fee.configure(), patch.object(live, "panels_for", panels_for):
            meta = live.study(root, mode)
    print(wire(meta).decode())


if __name__ == "__main__":
    main(sys.argv[1])

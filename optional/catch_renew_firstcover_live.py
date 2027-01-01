"""Stop and reopen an actual private CLI process for every action on a native shop."""

import json
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstcover as cli

from . import catch_renew_firstbasket_live as base
from . import catch_renew_firstcover_native_live as seller

lab, runtime = base.lab, base.runtime
need, now = base.need, base.now
basket, cart = base.relay, cli.watch.cart
MODES = ("ends", "html", "json", "html-cover", "json-cover")
CASES = ("steady", "threshold", "drop", "over", "sold", "early")


def invoke(folder, op, key, args=(), bridge=None):
    cmd = [
        sys.executable,
        "-B",
        "-S",
        "-m",
        cli.__name__,
        op,
        "--db",
        str(folder / key),
        *map(str, args),
    ]
    start = now()
    record = {"key": key, "op": op, "start": start, "calls": []}
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as p:
        try:
            if op in ("review", "confirm", "protect"):
                for line in p.stdout:
                    msg = json.loads(line)
                    if "action" in msg:
                        record["result"] = msg
                        break
                    call = {"op": msg["request"], "start": now()}
                    record["calls"].append(call)
                    answer = bridge(call, msg["data"])
                    if answer == "interrupt":
                        p.kill()
                        break
                    p.stdin.write(
                        (answer if type(answer) is str else json.dumps(answer)).encode()
                        + b"\n"
                    )
                    p.stdin.flush()
                record["exit"] = p.wait(timeout=8)
            else:
                out, _ = p.communicate(timeout=8)
                record.update(
                    exit=p.returncode, result=json.loads(out) if out else None
                )
        finally:
            if p.poll() is None:
                p.kill()
    record["end"] = now()
    return record


def study(zone, ask, folder):
    def api(op, **kw):
        return ask("firstinbox", op=op, **kw)

    ids = api("seed", prices=[60000, 50000])["ids"]
    until = now() // 1000 + 600

    def commit(p=60000, stock=True):
        return api(
            "commit",
            prices=[p, 50000],
            stock=[stock, True],
            fee=5000,
            ttl=until - now() // 1000 + 1,
        )

    def listing():
        info = api("products", fields=cart.FIELDS)
        raw = info.pop()
        rows = basket.feed.desk.native(raw.encode())
        info.append(basket.feed.desk.reduce_items(rows))
        return info, raw

    public = []
    doc = None
    for j, price in enumerate([60000, 59999, 60000]):
        stamp = commit(price)
        trace, raw = listing()
        read = now()
        rows = basket.feed.desk.native(raw.encode())
        doc = basket.observe(
            doc, rows, 5000, 110000, read // 1000, "trial", "winter", until
        )
        witness = api("basket", key=900, slots=[0, 1] if j == 0 else [])
        public.append(
            {
                "stamp": stamp,
                "listing": trace,
                "read": read,
                "witness": witness,
                "end": now(),
            }
        )
    data = {
        "zone": zone,
        "ids": ids,
        "versions": ask("versions"),
        "until": until,
        "public": public,
        "runs": [],
    }
    order = [(i, k, m) for i, (k, m) in enumerate((k, m) for k in CASES for m in MODES)]
    for key, fault, mode in order if zone == "UTC" else reversed(order):
        need(lab.screen({"reset": True}))
        protected = mode.endswith("-cover")
        use_html = mode in ("ends", "html", "html-cover")
        name = mode + "-" + fault
        saved = commit()
        initial = api("basket", key=key, slots=[0, 1])
        row = {
            "mode": mode,
            "fault": fault,
            "key": key,
            "initial": initial,
            "reset": saved,
            "sizes": [],
        }
        store = folder / "public"
        details = folder / "terms"
        for j in (1, 3):
            source = basket.cut(doc, j)
            if j == 3 and mode == "ends":
                source = basket.cut(doc, 1)
                source = source | {
                    "to": 2,
                    "frames": source["frames"]
                    + [[2, doc["frames"][-1][1], 5000, 110000, []]],
                }
            if use_html:
                page = base.tables.render(source)
                packet = base.tables.parse(page)
                raw = page.encode()
            else:
                raw = basket.encode(basket.packet(source, 0 if j == 1 else 1))
                packet = basket.decode(raw)
            row["sizes"].append(base.sizes(raw))
            store.write_bytes(basket.encode(packet))
            args = ["--file", store]
            if j == 1:
                args.extend(["--skus", *base.skus(0), "--limit", 110000])
            op = "start" if j == 1 else "receive"
            row[op] = invoke(folder, op, name, args)
            need(row[op]["exit"] == 0)
        if protected:
            policy = cli.declaration(doc, use_html)
            details.write_bytes(policy)
            row["sizes"].append(base.sizes(policy))

        def edit(fault=fault):
            if fault == "threshold" or fault == "over":
                return api("rates", fee=5000 + int(fault == "over"), threshold=110001)
            if fault == "drop":
                return commit(59999)
            if fault in ("sold", "early"):
                return commit(stock=False)
            raise ValueError("Unexpected change")

        def bridge(call, fields, key=key, fault=fault, protected=protected, edit=edit):
            kind = call["op"]
            if kind == "show":
                card = lab.screen(fields)
                call.update(
                    card=card,
                    reason=fields["reason"],
                    before=fields["before_ms"],
                    ceiling=fields["total"],
                    maxKRW=fields.get("maxKRW"),
                    expires=fields.get("shipping_until_ms"),
                )
                return {
                    k: fields[k] for k in ("ticket", "skus", "reason", "total", "seq")
                } | {"shown_ms": card["shown"]}
            ref = {"shop": "trial", "series": "winter"}
            if kind == "cover":
                need(
                    fields
                    == ref
                    | {"ttl_ms": 10000, "maxKRW": 5000, "board": basket.checkpoint(doc)}
                )
            else:
                need(
                    fields
                    == ref | {"path": cart.path() if kind == "products" else cart.CART}
                )
            if kind == "products":
                info, answer = listing()
            elif kind in ("cart", "final_cart"):
                info = api("basket", key=key, slots=[], raw=True)
                answer = info.pop()
            else:
                need(kind in ("cover", "covered"))
                reply = api(
                    kind,
                    key=key,
                    raw=True,
                    **(
                        {"ttl_ms": 10000, "deadline_ms": until * 1000}
                        if kind == "cover"
                        else {}
                    ),
                )
                info = reply.pop("cart")
                answer = reply | {"cart": json.loads(info.pop())}
                call.update(quote=reply)
            call.update(trace=info, obtained=now())
            if (fault == "early" and kind == ("cover" if protected else "cart")) or (
                fault not in ("early", "steady") and kind in ("final_cart", "covered")
            ):
                call.update(edit=edit(), changed=now())
            call["end"] = now()
            return answer

        op = "protect" if protected else "confirm"
        row["review"] = invoke(
            folder, op, name, ["--terms", details] if protected else [], bridge
        )
        event = row["review"]
        if event["exit"] != (2 if fault == "early" and mode != "ends" else 0):
            raise ValueError((name, event["exit"], [r["op"] for r in event["calls"]]))
        row["checked"] = now()
        row["post"] = api("basket", key=key, slots=[])
        row["control"] = api("basket", key=900, slots=[])
        row["end"] = now()
        data["runs"].append(row)
    data["orders"] = api("end")[0]
    need(data["orders"] == 0 and now() < until * 1000)
    return data


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(zone, ask, folder)


if __name__ == "__main__":
    for tz in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(tz)})

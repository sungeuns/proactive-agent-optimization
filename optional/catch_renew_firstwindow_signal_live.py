"""Exercise incremental public hints and one optional cart read per return."""

import json
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstwindow_signal as signal

from . import catch_renew_firstwindow_live as lab

app, seller, runtime, need, now = lab.app, lab.seller, lab.runtime, lab.need, lab.now
EXPORT = seller.PLUGIN.with_name("public.php")


def scenarios(zone):
    tail = [(95000 - i, 5000) for i in range(1, 18)]
    cases = [
        ("easy", [lab.ONE], lab.LOW),
        ("quiet", [lab.SAFE], lab.LOW),
        ("ends", [lab.ONE, *tail[:15]], (90000, 5000)),
        ("hidden", [lab.ONE, *tail], (90000, 5000)),
        ("twin", [lab.LOW, *tail], (90000, 5000)),
        ("moved", [lab.ONE], lab.LOW),
        ("cancel", [lab.ONE], lab.LOW),
    ]
    return cases if zone == "UTC" else cases[::-1]


def read(db, data, share=False, fail=False):
    args = [sys.executable, "-B", "-S", "-m", signal.__name__, "check", "--db", str(db)]
    if share:
        args.append("--share-after")
    begin = now()
    proc = subprocess.run(
        args,
        input=json.dumps(data).encode(),
        stdout=subprocess.PIPE,
        timeout=6,
        check=False,
    )
    need(proc.returncode == int(fail))
    return {"start": begin, "finish": now(), "value": json.loads(proc.stdout)}


def study(ask, zone, folder):
    def api(op, **opts):
        return ask("firstinbox", op=op, **opts)

    def change(pair):
        start = now()
        row = api("joint", price=pair[0], fee=pair[1], ttl=120)
        saved = now()
        raw = api("fresh", slot=0)
        raw.pop()
        need(raw[5] == [[pair[0], 0, pair[1], sum(pair), []]])
        return {
            "row": row,
            "begin": start,
            "saved": saved,
            "tested": now(),
            "truth": raw,
        }

    def cart(first=False, **args):
        begin = now()
        raw = api("prime" if first else "return", slot=0, **args)
        end = now()
        q = app.extract(raw.pop().encode(), "trial", "INBOX-0", end, now())
        return {"start": begin, "end": end, "raw": raw, "quote": q}

    shop = {
        "versions": ask("versions"),
        "seed": api("seed", prices=[95000]),
        "runs": [],
    }
    for i, (name, middle, final) in enumerate(scenarios(zone)):
        print(zone, name, file=sys.stderr, flush=True)
        need(lab.screen({"reset": True}) is True)
        db = folder / (name + ".db")
        r = {"case": name, "anchor": change(lab.HIGH), "initial": change(lab.LOW)}
        first = r["enroll"] = cart(i == 0)
        watch = r["watch"] = {
            "shop": "trial",
            "sku": "INBOX-0",
            "limit": 100000,
            "enabled": True,
            "until": now() // 1000 + 180,
        }
        r["register"] = lab.client(
            db, "register", {"watch": watch, "cart": first["quote"]}
        )
        r["missed"] = [change(x) for x in middle]
        lab.wait((first["end"] // 1000 + 1) * 1000 + 15)
        r["final"] = change(final)
        hint = r["hint"] = api("export")
        if name == "cancel":
            r["cancel"] = lab.client(db, "cancel", {})
        result = r["default"] = read(db, {"hint": hint})
        if result["value"]["action"] == "ask_permission":
            result = r["consent"] = read(db, {"hint": hint}, True)
        if result["value"]["action"] == "check":
            headers = result["value"]["headers"]
            if name == "moved":
                r["moved"] = change(lab.HIGH)
            f = r["fetch"] = cart(**({"after": headers[app.HEADER]} if headers else {}))
            payload = {"hint": hint, "cart": f["quote"]}
            attempt = r["decision"] = read(db, payload, bool(headers), name == "moved")
            if attempt["value"]["action"] == "candidate":
                d = attempt["value"]
                card = r["card"] = lab.screen(
                    {
                        "mode": "json",
                        "key": "0",
                        "sku": "INBOX-0",
                        "total": d["total"],
                        "until": d["before_ms"],
                    }
                )
                r["ack"] = lab.client(
                    db, "shown", {"seq": d["seq"], "shown_ms": card["shown"]}
                )
                r["repeat"] = read(db, {"hint": hint})
        r["done"] = now()
        shop["runs"].append(r)
    shop["orders"] = api("end")[0]
    return shop


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        lab.adapt(folder)
        path = folder / "store.php"
        key = "$op=$input['op'];"
        src = path.read_text()
        need(src.count(key) == 1)
        path.write_text(
            src.replace(
                key,
                key
                + "\nif ($op==='export') {require __DIR__.'/public.php';ow_reply(ow_firstwindow_public(get_option('ow_ib_ids')[0]));}\n",
            )
        )
        (folder / "public.php").write_bytes(EXPORT.read_bytes())
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone, folder)


if __name__ == "__main__":
    for zone in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(zone)})

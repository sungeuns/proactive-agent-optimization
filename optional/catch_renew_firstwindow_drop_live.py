"""Two separate carts. Only the poller runs on every tick."""

import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstwindow_drop as drop

from . import catch_renew_firstwindow_live as lab

seller, app, need, runtime, now = lab.seller, lab.app, lab.need, lab.runtime, lab.now
LENGTHS = {"UTC": 27, "Asia/Seoul": 33}


def path(steps):
    return [lab.LOW, *([lab.HIGH] * (steps - 2)), lab.ONE, lab.LOW]


def listen(db, data):
    start = now()
    response = subprocess.run(
        [sys.executable, "-B", "-S", "-m", drop.__name__, "check", "--db", str(db)],
        input=json.dumps(data).encode(),
        check=True,
        stdout=subprocess.PIPE,
        timeout=6,
    )
    return {"start": start, "finish": now(), "value": json.loads(response.stdout)}


def poll(db, q):
    t = now()
    with closing(sqlite3.connect(db)) as c, c:
        c.execute("BEGIN IMMEDIATE")
        record = json.loads(
            c.execute("SELECT record FROM window_state WHERE id=1").fetchone()[0]
        )
        w = record["watch"]
        app.review(w, None, q, t)
        head = q["extensions"][app.EXT]["now"]
        prev = record["previous"]
        need(prev[0] + 1 == head[0])
        out = {"action": "observe"}
        if q["total"] <= w["limit"] < sum(prev[2:4]):
            end = min(
                w["until"] * 1000, head[-1] * 1000, q["checked_ms"] + app.base.MAX_AGE
            )
            record["pending"] = {"row": head, "start": t, "stop": end}
            out = {
                "action": "candidate",
                "seq": head[0],
                "sku": "INBOX-0",
                "total": q["total"],
                "before_ms": end,
            }
        else:
            record["previous"] = head
        c.execute("UPDATE window_state SET record=? WHERE id=1", (json.dumps(record),))
    return {"start": t, "finish": now(), "value": out}


def study(ask, zone, folder):
    def api(op, **opts):
        return ask("firstinbox", op=op, **opts)

    def change(pair, ttl):
        begin = now()
        row = api("joint", price=pair[0], fee=pair[1], ttl=ttl)
        saved = now()
        raw = api("fresh", slot=0)
        raw.pop()
        need(raw[5] == [[pair[0], 0, pair[1], sum(pair), []]])
        return {
            "begin": begin,
            "row": row,
            "saved": saved,
            "truth": raw,
            "tested": now(),
        }

    def read(mode, first=False):
        begin = now()
        raw = api("prime" if first else "return", slot=0, channel=mode)
        end = now()
        q = app.extract(raw.pop().encode(), "trial", "INBOX-0", end, now())
        return {"start": begin, "raw": raw, "end": end, "quote": q}

    n = LENGTHS[zone]
    store = {
        "versions": ask("versions"),
        "seed": api("seed", prices=[95000]),
        "steps": n,
    }
    db = {k: folder / (k + ".db") for k in ["current", "json"]}
    state = store["initial"] = change(lab.LOW, 300)
    w = store["watch"] = {
        "shop": "trial",
        "sku": "INBOX-0",
        "enabled": True,
        "limit": 100000,
        "until": now() // 1000 + 300,
    }
    need(lab.screen({"reset": True}) is True)
    for mode, path_db in db.items():
        f = read(mode, True)
        store[mode] = {
            "first": f,
            "register": lab.client(
                path_db, "register", {"watch": w, "cart": f["quote"]}
            ),
        }
    store["runs"] = []
    for i, pair in enumerate(path(n)[1:], 1):
        print(zone, i, file=sys.stderr, flush=True)
        prior = state
        state = change(pair, 5 if i == n else 300)
        r = {"publication": state}
        store["runs"].append(r)
        note = drop.publish(
            {"sku": "INBOX-0", "currency": "KRW", "rows": [prior["row"], state["row"]]}
        )
        modes = ["current"]
        if note:
            r["note"] = note
            plan = r["plan"] = listen(db["json"], {"note": note})
            if plan["value"]["action"] == "check":
                modes.append("json")
        if zone != "UTC":
            modes.reverse()
        for mode in modes:
            f = read(mode)
            q = f["quote"]
            handle = db[mode]
            result = (
                listen(handle, {"note": note, "cart": q})
                if mode == "json"
                else poll(handle, q)
            )
            v = r[mode] = {"fetch": f, "decision": result}
            d = result["value"]
            if d["action"] == "candidate":
                card = v["card"] = lab.screen(
                    {
                        "mode": mode,
                        "key": "0",
                        "sku": "INBOX-0",
                        "total": d["total"],
                        "until": d["before_ms"],
                    }
                )
                v["ack"] = lab.client(
                    handle, "shown", {"seq": d["seq"], "shown_ms": card["shown"]}
                )
                v["stop"] = lab.client(handle, "cancel", {})
                v["again"] = lab.client(handle, "next", {})
    store["orders"] = api("end")[0]
    return store


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        lab.adapt(folder)
        bridge = folder / "store.php"
        old = bridge.read_text()
        key = '$file=getcwd()."/guest-$slot";'
        need(old.count(key) == 1)
        bridge.write_text(
            old.replace(
                key,
                key
                + " if (($GLOBALS['input']['channel']??'')==='json') $file.='-listener';",
            )
        )
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone, folder)


if __name__ == "__main__":
    for zone in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(zone)})

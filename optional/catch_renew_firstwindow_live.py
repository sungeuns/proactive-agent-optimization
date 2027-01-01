"""Isolated seller, fresh guest witnesses and a genuinely stopped and reopened SQLite client."""

import json
import random
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstwindow_client as reader
from . import catch_renew_firstwindow_seller_live as seller

app = reader.app
need = app.need
runtime = seller.runtime
LOW = (95000, 5000)
HIGH = (100000, 5000)
ONE = (95000, 5001)
SAFE = (94000, 5000)
UP = (96000, 4000)
DOWN = (94000, 6000)


def now():
    return time.time_ns() // 1000000


def wait(t):
    time.sleep(max(0, t - now()) / 1000)


def emit(data):
    print(json.dumps(data, separators=(",", ":")), flush=True)


def screen(data):
    emit({"screen": data})
    return json.loads(sys.stdin.readline())


def client(db, verb, data, fail=False):
    before = now()
    p = subprocess.run(
        [sys.executable, "-B", "-S", "-m", app.__name__, verb, "--db", str(db)],
        input=json.dumps(data).encode(),
        stdout=subprocess.PIPE,
        check=False,
        timeout=10,
    )
    need(p.returncode == int(fail))
    return {"start": before, "finish": now(), "value": json.loads(p.stdout)}


def scenarios(zone):
    tail = [(95000 - i, 5000) for i in range(1, 36)]
    lower = (90000, 5000)
    cases = [
        ("first", HIGH, [], LOW),
        ("same", LOW, [], LOW),
        ("fee", LOW, [ONE], LOW),
        ("item", LOW, [(95001, 5000)], LOW),
        ("long", LOW, [ONE, *tail[:17]], lower),
        ("longFlat", LOW, tail[:17], lower),
        ("boundary", LOW, [ONE, *tail[:14]], lower),
        ("edge", LOW, [ONE, *tail[:15]], lower),
        ("more", LOW, [HIGH, *tail], lower),
        ("two", LOW, [ONE, LOW, ONE], LOW),
        ("split", LOW, [UP, DOWN], LOW),
        ("below", LOW, [SAFE], LOW),
        ("outside", LOW, [HIGH], ONE),
        ("late", LOW, [ONE], LOW),
        ("withdrawn", LOW, [HIGH], LOW),
    ]
    random.Random(363 + int(zone == "UTC")).shuffle(cases)
    return cases


JOINT = """
if ($op==='joint') {
    $id=get_option('ow_ib_ids')[0];
    $p=wc_get_product($id);
    $p->set_sale_price((string)$input['price']);
    $p->set_price((string)$input['price']);
    ib_ok($p->save()===$id);
    ib_shipping(110000,$input['fee']);
    ow_reply(ow_firstwindow_publish($id,time()+$input['ttl']));
}
"""


def adapt(folder):
    path = folder / "store.php"
    data = path.read_text()
    for a, b in [
        ("$op=$input['op'];", "$op=$input['op'];" + JOINT),
        (
            "$codes,$bytes,$out,$extension];",
            "$codes,$bytes,$out,$extension,wp_json_encode($cart,JSON_THROW_ON_ERROR)];",
        ),
    ]:
        need(data.count(a) == 1)
        data = data.replace(a, b)
    path.write_text(data)


def study(ask, zone, work):
    rows = []

    def api(op, **kwargs):
        return ask("firstinbox", op=op, **kwargs)

    def change(pair, ttl):
        price, fee = pair
        record = {"begin": now()}
        row = record["row"] = api("joint", price=price, fee=fee, ttl=ttl)
        record["saved"] = now()
        need(row and row[2:4] == [price, fee])
        rows.append(row)
        witness = record["truth"] = api("fresh", slot=0)
        witness.pop()
        record["tested"] = now()
        need(
            witness[5] == [[price, 0, fee, price + fee, []]]
            and witness[6]["now"] == row
        )
        return record

    def read(state, first=False, **params):
        r = {
            "start": now(),
            "raw": api("prime" if first else "return", slot=0, **params),
            "end": now(),
        }
        cart = r["raw"].pop()
        need(r["raw"][6]["now"] == state["row"] and r["raw"][5] == state["truth"][5])
        r["quote"] = app.extract(cart.encode(), "trial", "INBOX-0", r["end"], now())
        return r

    out = {"versions": ask("versions"), "seed": api("seed", prices=[95000]), "runs": []}
    out["anchor"] = change(HIGH, 120)
    for index, (name, initial, hidden, final) in enumerate(scenarios(zone)):
        print(zone, name, file=sys.stderr, flush=True)
        db = work / (name + ".sqlite")
        need(screen({"reset": True}) is True)
        r = {"case": name, "initial": change(initial, 120)}
        enroll = r["enroll"] = read(r["initial"], index == 0)
        prior = enroll["raw"][6]["now"]
        watch = r["watch"] = {
            "shop": "trial",
            "sku": "INBOX-0",
            "enabled": True,
            "limit": 100000,
            "until": now() // 1000 + 180,
        }
        r["register"] = client(
            db, "register", {"watch": watch, "cart": enroll["quote"]}
        )
        if name == "withdrawn":
            r["cancel"] = client(db, "cancel", {})
        r["missed"] = [change(x, 120) for x in hidden]
        wait((enroll["end"] // 1000 + 1) * 1000 + 20)
        state = r["final"] = change(final, 3)
        stop = state["row"][-1] * 1000
        need(state["tested"] < stop)
        if name == "late":
            wait(stop)
            r["restoring"] = now()
            state = r["closed"] = change(HIGH, 120)
        nxt = r["next"] = client(db, "next", {})
        if name != "withdrawn":
            after = nxt["value"]["headers"][app.HEADER]
            rr = r["fetch"] = read(state, after=after)
            quote = rr["quote"]
            check = r["resume"] = client(db, "resume", {"cart": quote})
            methods = list(reader.MODES)
            if zone != "UTC":
                methods.reverse()
            r["decisions"] = {}
            for method in methods:
                item = r["decisions"][method] = reader.masked(
                    method, rows, prior, watch, quote, now()
                )
                if method == "json":
                    need(item["candidate"] == (check["value"]["action"] == "candidate"))
                if item["candidate"]:
                    response = screen(
                        {
                            "mode": method,
                            "key": "0",
                            "sku": "INBOX-0",
                            "total": quote["total"],
                            "until": min(quote["checked_ms"] + app.base.MAX_AGE, stop),
                        }
                    )
                    item["screen"] = response
                    if method == "json" and "shown" in response:
                        r["ack"] = client(
                            db,
                            "shown",
                            {
                                "seq": check["value"]["seq"],
                                "shown_ms": response["shown"],
                            },
                        )
            r["again"] = client(db, "next", {})
            r["replay"] = client(db, "resume", {"cart": quote}, fail=True)
        if name != "late":
            wait(stop)
            r["restoring"] = now()
            r["closed"] = change(HIGH, 120)
        r["done"] = now()
        out["runs"].append(r)
    out["orders"] = api("end")[0]
    return out


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        adapt(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone, folder)


if __name__ == "__main__":
    for zone in ("UTC", "Asia/Seoul"):
        emit({"finished": measure(zone)})

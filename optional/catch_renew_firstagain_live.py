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

from . import catch_renew_firstagain_client as reader
from . import catch_renew_firstagain_seller_live as seller

app = reader.app
need = app.need
runtime = seller.runtime
LOW = (95000, 5000)
HIGH = (100000, 5000)
ONE = (95000, 5001)
SAFE = (94000, 5000)
UP = (96000, 4000)
DOWN = (94000, 6000)


def scenarios(zone):
    tail = [(94000 + i, 5000) for i in range(7)]
    cases = [
        ("first", HIGH, [], LOW),
        ("same", LOW, [], LOW),
        ("fee", LOW, [ONE], LOW),
        ("item", LOW, [(95001, 5000)], LOW),
        ("both", LOW, [(95001, 5001)], LOW),
        ("split", LOW, [UP, DOWN], LOW),
        ("splitReverse", LOW, [DOWN, UP], LOW),
        ("offset", LOW, [(96000, 4001)], LOW),
        ("below", LOW, [SAFE], LOW),
        ("outside", LOW, [HIGH], ONE),
        ("two", LOW, [ONE, LOW, HIGH], LOW),
        ("evicted", LOW, [ONE, *tail], LOW),
        ("kept", LOW, [ONE, *tail[:-1]], LOW),
        ("unknown", LOW, [SAFE, *tail], LOW),
        ("late", LOW, [ONE], LOW),
        ("withdrawn", LOW, [HIGH], LOW),
    ]
    random.Random(362 + int(zone == "UTC")).shuffle(cases)
    return cases


def now():
    return time.time_ns() // 1000000


def wait(t):
    time.sleep(max(0, t - now()) / 1000)


def emit(data):
    print(json.dumps(data, separators=(",", ":")), flush=True)


def screen(data):
    emit({"screen": data})
    return json.loads(sys.stdin.readline())


def client(db, verb, data):
    before = now()
    p = subprocess.run(
        [sys.executable, "-B", "-S", "-m", app.__name__, verb, "--db", str(db)],
        input=json.dumps(data).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=10,
    )
    return {"start": before, "finish": now(), "value": json.loads(p.stdout)}


def study(ask, zone, work):
    def api(op, **kwargs):
        return ask("firstinbox", op=op, **kwargs)

    def change(pair, ttl):
        price, fee = pair
        record = {"begin": now()}
        need(api("change", price=price, fee=fee, minimum=110000) == [price])
        record["changed"] = now()
        end, docs = api("confirm", slot=0, ttl=ttl, count=1)
        record["saved"] = now()
        doc = docs[0]
        need(doc and doc["rows"][-1][2:] == [price, fee, end])
        record["doc"] = doc
        record["truth"] = api("fresh", slot=0)
        record["tested"] = now()
        need(
            record["truth"][6] == doc
            and record["truth"][5] == [[price, 0, fee, price + fee, []]]
        )
        return record

    def read(state, first=False):
        r = {
            "start": now(),
            "raw": api("prime" if first else "return", slot=0),
            "end": now(),
        }
        need(r["raw"][6] == state["doc"] and r["raw"][5] == state["truth"][5])
        return r

    out = {"versions": ask("versions"), "seed": api("seed", prices=[95000]), "runs": []}
    for index, (name, initial, hidden, final) in enumerate(scenarios(zone)):
        print(zone, name, file=sys.stderr, flush=True)
        db = work / (name + ".sqlite")
        need(screen({"reset": True}) is True)
        r = {"case": name, "initial": change(initial, 120)}
        enroll = r["enroll"] = read(r["initial"], index == 0)
        prior = enroll["raw"][6]["rows"][-1]
        watch = r["watch"] = {
            "shop": "trial",
            "sku": "INBOX-0",
            "enabled": True,
            "limit": 100000,
            "until": now() // 1000 + 180,
        }
        r["register"] = client(
            db,
            "register",
            {"watch": watch, "cart": reader.terms(enroll["raw"], enroll["end"])},
        )
        if name == "withdrawn":
            r["cancel"] = client(db, "cancel", {})
        r["missed"] = [change(x, 120) for x in hidden]
        # WC uses integer seconds for shipping cache changes. A new confirmation
        # must not reuse the enrollment cart's cache generation.
        wait((enroll["end"] // 1000 + 1) * 1000 + 20)
        state = r["final"] = change(final, 3)
        stop = state["doc"]["rows"][-1][-1] * 1000
        need(state["tested"] < stop)
        if name not in ("late", "withdrawn"):
            rr = r["fetch"] = read(state)
            quote = reader.terms(rr["raw"], rr["end"])
            check = r["resume"] = client(db, "check", {"cart": quote})
            methods = list(reader.MODES)
            if zone != "UTC":
                methods.reverse()
            r["decisions"] = {}
            for method in methods:
                t = now()
                active, size = reader.masked(method, prior, watch, quote, t)
                item = r["decisions"][method] = {
                    "at": t,
                    "candidate": active,
                    "bytes": size,
                }
                if method == "json":
                    need(active == (check["value"]["action"] == "candidate"))
                if active:
                    response = screen(
                        {
                            "mode": method,
                            "key": "0",
                            "sku": "INBOX-0",
                            "total": quote["total"],
                            "until": min(quote["checked_ms"] + app.MAX_AGE, stop),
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
            r["again"] = client(db, "check", {"cart": quote})
        wait(stop)
        r["restoring"] = now()
        need(api("change", price=HIGH[0], fee=HIGH[1], minimum=110000) == [HIGH[0]])
        r["closed"] = api("fresh", slot=0)
        if name == "late":
            r["after"] = api("return", slot=0)
        if name == "withdrawn":
            r["again"] = client(db, "check", {})
        r["done"] = now()
        out["runs"].append(r)
    out["orders"] = api("end")[0]
    return out


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone, folder)


if __name__ == "__main__":
    for zone in ("UTC", "Asia/Seoul"):
        emit({"finished": measure(zone)})

"""Two paired SQLite clients share a fresh lab cart. Kill only our own child."""

import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstinbox as inbox

from . import catch_renew_firstgrid_live as lab

need, now, wait, emit, runtime = lab.need, lab.now, lab.wait, lab.emit, lab.runtime
pages = inbox.pages
MODES = ("grid", "inbox")
CASES = (
    "normal",
    "write",
    "commit",
    "output",
    "paint",
    "ack",
    "free",
    "fee",
    "restore",
    "stock",
    "off",
    "expired",
)


def screen(**msg):
    emit({"screen": msg})
    return json.loads(sys.stdin.readline())


def launch(mode, cut, folder, watch, db, quote):
    info = {
        "mode": mode,
        "cut": cut,
        "folder": str(folder),
        "watch": watch,
        "db": str(db),
        "quote": quote,
    }
    with subprocess.Popen(
        [sys.executable, "-B", "-S", "-m", "optional.catch_renew_firstinbox_worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as p:

        def send(cmd):
            print(cmd, file=p.stdin, flush=True)

        try:
            send(json.dumps(info))
            first = json.loads(p.stdout.readline())
            out = {"first": first}
            if cut in ("write", "commit"):
                need(first["stage"] == cut)
            elif cut != "output" and first["card"]["action"] != "over":
                card = first["card"]
                out["display"] = screen(
                    mode=mode,
                    key=card.get("card", "grid"),
                    sku=card["sku"],
                    total=card["total"],
                    until=card.get("until_ms", card.get("stop", 0) * 1000),
                )
                if cut != "paint":
                    send("shown")
                    out["finish"] = json.loads(p.stdout.readline())
                    need(out["finish"]["stage"] == "finished")
            if cut == "normal":
                send("exit")
            else:
                p.kill()
            out["exit"] = p.wait(timeout=5)
            out["end"] = now()
            need(out["exit"] == (0 if cut == "normal" else -9))
        finally:
            if p.poll() is None:
                p.kill()
    with closing(sqlite3.connect(db)) as c:
        need(c.execute("PRAGMA integrity_check").fetchone() == ("ok",))
        if mode == "grid":
            out["pending"] = c.execute("SELECT COUNT(*) FROM pending").fetchone()[0]
        else:
            out["phase"] = c.execute("SELECT phase FROM slot").fetchone()[0]
    return out


def sync(mode, folder, watch, db):
    if mode == "grid":
        return pages.visit(folder, watch, db, now() // 1000, include_pending=True)[
            "check_cart"
        ]
    return inbox.sync(folder, watch, db)


def trial(call, ids, kind, slot, root, reverse):
    stop = now() // 1000 + 8
    base = call("base", start=stop - 30, stop=stop)
    pid = ids[slot]
    item = base[slot]
    watch = {
        "store": "trial",
        "items": [{"id": pid, "sku": item["sku"], "enabled": True, "cap": 110000}],
    }
    modes = MODES[::-1] if reverse else MODES
    db = {mode: root / (mode + ".db") for mode in modes}

    def publish(name, at, rows):
        folder = root / name
        pages.publish({"store": "trial", "asof": at, "public": rows}, folder)
        return folder

    screen(reset=True)
    started = now()
    old = publish("old", started // 1000 - 1, base)
    for mode in modes:
        need(not sync(mode, old, watch, db[mode]))
    sale = call("save", id=pid, available=True, lower=True)
    folder = publish("new", sale["at"] // 1000, sale["rows"])
    cut = kind if kind in CASES[:6] else "output"
    result = {
        "kind": kind,
        "slot": slot,
        "base": base,
        "started": started,
        "stop": stop * 1000,
        "sale": sale,
        "rounds": [],
    }
    for attempt in range(2):
        if attempt:
            screen(hide=True)
            cut = "normal"
            if kind == "off":
                watch["items"][0]["enabled"] = False
            elif kind == "expired":
                wait(stop * 1000 + 30)
            elif kind in ("stock", "restore"):
                wait((sale["at"] // 1000 + 1) * 1000 + 5)
                change = call(
                    "save",
                    id=pid,
                    available=kind != "stock",
                    lower=True,
                    restore=kind == "restore",
                )
                result["change"] = change
                folder = publish("latest", change["at"] // 1000, change["rows"])
        data = {"at": now()}
        jobs = {mode: sync(mode, folder, watch, db[mode]) for mode in modes}
        data["jobs"] = jobs
        if any(jobs.values()):
            fee = {"free": 0, "fee": 5001}.get(kind, 5000) if attempt else 5000
            cart = call("quote", id=pid, fee=fee)
            data["cart"] = cart
            for mode in modes:
                if not jobs[mode]:
                    continue
                (job,) = jobs[mode]
                q = dict(
                    job,
                    currency="KRW",
                    stock=True,
                    quantity=1,
                    fee=cart["result"]["fee"],
                    total=cart["result"]["total"],
                )
                need(
                    (q["id"], q["sku"], q["price"])
                    == (cart["id"], cart["sku"], cart["result"]["items"])
                )
                if mode == "grid":
                    q.update(store="trial", at=cart["end"] // 1000)
                else:
                    q["checked_ms"] = cart["end"]
                data[mode] = launch(mode, cut, folder, watch, db[mode], q)
        result["rounds"].append(data)
    result["tail"] = {mode: sync(mode, folder, watch, db[mode]) for mode in modes}
    result["end"] = now()
    wait(stop * 1000 + 1050)
    result["closed"] = call("close", id=pid)
    return result


def run():
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    need(src.count(tag) == 1)
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        (folder / "bootstrap.php").write_text(
            src.replace(tag, "if ($role==='grid') require __DIR__.'/grid.php';\n" + tag)
        )
        (folder / "grid.php").write_bytes(lab.PHP.read_bytes())
        for i, zone in enumerate(lab.arms.ZONES):
            with (
                patch.object(runtime, "HERE", folder),
                runtime.store(zone, bytecode=True) as ask,
            ):

                def call(action, run=ask, **params):
                    return run("grid", action=action, **params)

                ids = call("seed")
                emit({"versions": ask("versions"), "ids": ids})
                for k, kind in enumerate(CASES[::-1] if i else CASES):
                    with tempfile.TemporaryDirectory() as tmp:
                        emit(
                            {
                                "finished": trial(
                                    call, ids, kind, k + 12 * i, Path(tmp), bool(i)
                                )
                            }
                        )


if __name__ == "__main__":
    run()

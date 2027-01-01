"""Independent local wake processes, MCP resources, HTTP carts and displays."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from queue import SimpleQueue
from unittest.mock import patch

from tools import offerwatch_renew_choice as watch
from tools import offerwatch_renew_rechecktime_agent as agent

from . import catch_renew_rechecktime_live as old
from .catch_renew_rechecktime_live import (
    MS,
    NS,
    ZONE,
    base,
    d,
    need,
    query,
    sleep_until,
    stamp,
)

POLICIES = {
    "direct": 0,
    "fast": 250,
    "slow": 2000,
    "changes": 120000,
    "timer": 120000,
    "hybrid": 120000,
}
LANES = list(product(("html", "json"), POLICIES))
NOTICE = {**d.EVENTS, 78: ("OW-G", False)}
CMD = [sys.executable, "-B", "-S", "-m", "tools.offerwatch_renew_"]


def child(stack, name, *args):
    proc = subprocess.Popen(
        [*CMD[:-1], CMD[-1] + name, *map(str, args)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stack.enter_context(proc)
    stack.callback(proc.terminate)
    return proc


def rpc(proc, method, params):
    before = NS()
    doc = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    proc.stdin.write(json.dumps(doc).encode() + b"\n")
    proc.stdin.flush()
    reply = json.loads(proc.stdout.readline())
    return before, NS(), reply["result"]


def pull(proc):
    begin, end, out = rpc(proc, "resources/read", {"uri": agent.URI})
    record = json.loads(out["contents"][0]["text"])
    need(record["state"] == "ready")
    return [begin, end, [a["sku"] for a in record["items"]]]


def publish(folder, rows):
    path = folder / "next"
    path.write_text(json.dumps({"format": agent.FORMAT, "watches": rows}))
    at = NS()
    path.replace(folder / "w.json")
    return at


def listen(queue, proc, i):
    for line in proc.stdout:
        at = NS()
        value = json.loads(line)
        queue.put((at, i, value))


def alarms(queue, i, base_ms):
    for ms in range(base_ms + 2000, base_ms + 54000, 2000):
        sleep_until(ms * MS)
        queue.put((NS(), i, None))


def actions(ask, origin, dirs, rows):
    output = []
    for t, (key, release) in NOTICE.items():
        if t == 78:
            sleep_until((origin + t * 1000 + 50) * MS)
            record = None
        else:
            record = old.action(ask, origin, t, key, release)
        received = stamp()
        row = rows[d.SKUS.index(key)]
        if t == 78:
            row["state"] = "revoked"
        else:
            row.update(
                receivedAt=received, hint={"reviewAt": received if release else None}
            )
        updates = [publish(p, rows) if p else None for p in dirs]
        output.append(
            {
                "t": t,
                "action": record,
                "received": received,
                "row": row.copy(),
                "updates": updates,
            }
        )
    return output


def run(ctx, desks, root, rep):
    ask = ctx[0]
    setup = ask(
        "shelf",
        op="prepareTimer",
        prices=dict.fromkeys(d.SKUS, 97000),
        rates={ZONE: 4000, "63122": 4001},
        reserve=None,
        out=None,
        extra="",
    )
    initial = query(ctx, "full", list(d.SKUS))[0]
    verify = [query(ctx, "cart", [k])[0] for k in d.SKUS]
    prefs = [{"sku": k, "goal": "save", "cap": 100000, "minimum": 1000} for k in d.SKUS]
    sequence = LANES[:: -1 if rep else 1]
    dirs = []
    lanes = []
    for i, (fmt, method) in enumerate(sequence):
        db = root / f"db{i}"
        need(
            watch.update(
                db, "enroll", rows=[old.price_row(initial)], prefs=prefs, consent=True
            )
            == {"count": 8}
        )
        lanes.append({"format": fmt, "method": method, "joined": NS()})
        place = root / str(i)
        place.mkdir()
        dirs.append(place if method != "direct" else None)
    origin = (stamp() // 1000 + 2) * 1000
    b = 38 if rep else 36
    holds = []
    for i, k in enumerate(d.SKUS):
        record = old.action(ask, origin, i * 4, k, False)
        need(record["until"] == origin + (60 + 4 * i) * 1000)
        holds.append(record)
    sale = ask("shelf", op="timerSale")
    blocked = [query(ctx, "cart", [k])[0] for k in d.SKUS]
    print("held", rep, stamp() - origin, file=sys.stderr, flush=True)
    start = origin + b * 1000
    board = d.announce(sale, start)["fine"]
    rows = [
        {
            "sku": k,
            "state": "active",
            "receivedAt": start,
            "until": v["until"],
            "cost": 1000,
            "hint": board[k],
        }
        for k, v in sale["catalog"].items()
    ]
    done = [set() for lane in lanes]
    servers = {}
    workers = {}
    requests = []
    q = SimpleQueue()
    listeners = []
    with ThreadPoolExecutor(max_workers=16) as pool, ExitStack() as stack:
        for i, p in enumerate(dirs):
            if p:
                servers[i] = child(stack, "rechecktime_agent", "serve", p / "w.json")
        for i, proc in servers.items():
            x, y, res = rpc(proc, "initialize", {"protocolVersion": "2025-11-25"})
            need(res["capabilities"] == {"resources": {}})
            lanes[i]["session"] = [x, y]
        need(stamp() < start)
        frames = pool.submit(old.capture, desks, origin, b)
        sleep_until(start * MS)
        for i, lane in enumerate(lanes):
            row, ends, n = d.prices.read(sale, lane["format"], True)
            row["at"] = start
            need(watch.update(root / f"db{i}", "scan", rows=[row]) == {"count": 8})
            lane.update(size=n, opened=NS())
            if dirs[i]:
                lane["published"] = publish(dirs[i], rows)
        edits = pool.submit(actions, ask, origin, dirs, rows)
        phase = 1050 if rep else 250
        sleep_until((start + phase) * MS)
        for i, lane in enumerate(lanes):
            method = lane["method"]
            lane["started"] = NS()
            if dirs[i]:
                policy = "poll" if method in ("fast", "slow") else method
                proc = child(
                    stack,
                    "duewatch",
                    dirs[i] / "w.json",
                    "--guard-ms",
                    POLICIES[method],
                    "--policy",
                    policy,
                    "--limit-ms",
                    origin + 92000 - stamp(),
                    "--stats",
                )
                workers[i] = proc
                listeners.append(pool.submit(listen, q, proc, i))
            else:
                listeners.append(pool.submit(alarms, q, i, start + phase))

        def finish():
            sleep_until((origin + 92700) * MS)
            q.put(None)

        pool.submit(finish)
        revoked = set()
        while (event := q.get()) is not None:
            seen, i, value = event
            db = root / f"db{i}"
            rec = {"heard": seen, "lane": i, "take": NS(), "carts": []}
            requests.append(rec)
            if stamp() >= origin + 78050 and i not in revoked:
                need(watch.update(db, "revoke", sku="OW-G") == {"revoked": True})
                revoked.add(i)
                rec["revoked"] = NS()
            if value is None:
                now = stamp()
                keys = [
                    k
                    for k in d.SKUS
                    if k not in done[i]
                    and not (i in revoked and k == "OW-G")
                    and now + 1000 < ends[k]
                ]
                rec["now"] = now
                if not keys:
                    rec["finish"] = NS()
                    continue
                shared, values = query(ctx, "full", keys)
                rec["full"] = shared
                targets = [k for k in keys if values[k] is not None]
            else:
                rec["signal"] = value
                need(value["state"] == "ready")
                rec["read"] = pull(servers[i])
                targets = [
                    v["sku"] for v in value["items"] if v["sku"] in rec["read"][2]
                ]

            for k in targets:
                cart = query(ctx, "cart", [k])[0]
                bill = cart["result"]
                result = {"cart": cart}
                rec["carts"].append(result)
                if bill["status"] != 201:
                    continue
                (item,) = [
                    v for v in watch.update(db, "pending")["items"] if v["sku"] == k
                ]
                fields = {key: v for key, v in item.items() if key != "price"}
                fields.update(
                    total=bill["total"], available=True, observed_ms=cart["end"] // MS
                )
                result["ok"] = watch.update(db, "confirm", quote=fields)["confirmed"]
                need(not watch.update(db, "confirm", quote=fields)["confirmed"])
                done[i].add(k)
                if value is not None:
                    result["read"] = pull(servers[i])
                current = value is None or k in result["read"][2]
                result["decided"] = NS()
                if current and result["ok"] and stamp() + 1000 < ends[k]:
                    before = NS()
                    tag = desks[i].send(k, 760)
                    result["issue"] = [before, NS(), tag]
            rec["finish"] = NS()
            if targets:
                print(
                    i,
                    (seen // MS - origin),
                    (rec["finish"] // MS - origin),
                    targets,
                    file=sys.stderr,
                    flush=True,
                )
        for fut in listeners:
            fut.result(timeout=2)
        for i, proc in workers.items():
            need(proc.wait(timeout=3) == 0)
            lanes[i]["stats"] = json.loads(proc.stderr.read())
        changes = edits.result()
        samples = frames.result()
    need(all(s.state() == "blank" for s in desks))
    return {
        "setup": setup,
        "initial": initial,
        "verify": verify,
        "origin": origin,
        "holds": holds,
        "sale": sale,
        "blocked": blocked,
        "begin": b,
        "hints": board,
        "lanes": lanes,
        "changes": changes,
        "requests": requests,
        "frames": samples,
    }


if __name__ == "__main__":
    original = Path.read_text

    def custom(path, *a, **kw):
        if path == old.HERE / "catch_renew_clock.php":
            path = old.HERE / "catch_renew_rechecktime.php"
        return original(path, *a, **kw)

    with (
        patch.object(Path, "read_text", custom),
        patch.object(base, "study", old.study),
        patch.object(d, "LANES", LANES),
        patch.object(old, "run", run),
    ):
        base.main(sys.argv[1])

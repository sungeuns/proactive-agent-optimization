"""A seller publishes before a real delivery-rate change. Local network only."""

import http.client
import json
import socket
import sys
import threading
import time
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstinbox_store_live as store
from . import catch_renew_firstplan_arms as a

need = a.need


def now():
    return time.time_ns() // 1000000


def wait(second):
    time.sleep(max(0, second * 1000 + 5 - now()) / 1000)


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def screen(**kw):
    emit({"screen": kw})
    return json.loads(sys.stdin.readline())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        name = self.path[1:]
        need(name in self.server.bodies and "Cookie" not in self.headers)
        self.server.seen.append([name, now()])
        body = self.server.bodies[name]
        self.send_response(200)
        self.send_header(
            "Content-Type",
            ("text/html" if name.endswith(".html") else "application/json")
            + "; charset=utf-8",
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def fetch(server, name):
    client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    start = now()
    try:
        client.request("GET", "/" + name)
        response = client.getresponse()
        body = response.read(131073)
        need(
            response.status == 200
            and len(body) == int(response.getheader("Content-Length"))
        )
    finally:
        client.close()
    return {
        "name": name,
        "start": start,
        "end": now(),
        "bytes": len(body),
        "sha": sha256(body).hexdigest(),
        "body": body.decode(),
    }


def display(mode, carts, private, end):
    found = []
    for cart in carts:
        i = cart[0]
        if a.eligible(cart, private[i]) and now() < end * 1000:
            found.append(
                screen(
                    mode=mode,
                    key=str(i),
                    sku="INBOX-" + str(i),
                    total=cart[-1][-1][3],
                    until=end * 1000,
                )
            )
    return found


def trial(call, case, reverse, server, op):
    def edit(pair):
        need(call("edit", min=pair[0], cost=pair[1], short=False) == [True])

    edit(a.BASE)
    old = [call(op, slot=i) for i in range(10)]
    before = call("read")
    private = a.watches(old)
    start = now() // 1000
    edge = start + 2
    end = edge + a.SECONDS
    announced, actual = a.CASES[case]
    plan = a.document(start, edge, end, announced)
    server.seen = []
    server.bodies = {
        "old.html": a.calendar.render(
            a.document(start, edge, end, None), "html"
        ).encode(),
        "plan.html": a.calendar.render(plan, "html").encode(),
        "plan.json": a.calendar.render(plan, "json").encode(),
    }
    reads = {
        mode: fetch(server, ("old" if mode == "old" else "plan") + "." + k)
        for mode, k in a.PUBLIC.items()
        if mode != "origin"
    }
    need(now() < edge * 1000)
    wait(edge)
    edit(actual)
    changed = now()
    latest = call("read")
    server.bodies["now.json"] = a.calendar.render(
        a.after(edge, end, latest["terms"]), "json"
    ).encode()
    reads["origin"] = fetch(server, "now.json")
    runs = {}
    for mode in a.MODES[::-1] if reverse else a.MODES:
        need(screen(reset=True))
        at = now()
        offer = (
            a.calendar.read(reads[mode]["body"], a.PUBLIC[mode])
            if mode in a.PUBLIC
            else None
        )
        carts = []
        for i in range(4 - int(mode in a.PUBLIC)):
            ranking = a.rank(mode, offer, at // 1000, private, reverse, carts)
            if i >= len(ranking):
                break
            carts.append(call("return", slot=ranking[i]))
        finish = now()
        cards = display(mode, carts, private, end)
        runs[mode] = {"at": at, "carts": carts, "finish": finish, "screen": cards}
    truth = [call("fresh", slot=i) for i in range(10)]
    check = call("read")
    done = now()
    need(done < end * 1000)
    wait(end)
    edit(a.BASE)
    restored = call("read")
    return {
        "case": case,
        "base": before,
        "old": old,
        "start": start,
        "edge": edge,
        "end": end,
        "changed": changed,
        "actual": latest,
        "reads": reads,
        "requests": server.seen,
        "runs": runs,
        "truth": truth,
        "check": check,
        "done": done,
        "restored": restored,
    }


def series(ask, zone):
    def call(op, **params):
        return ask("firstinbox", op=op, **params)

    seed = call("seed", prices=a.PRICES)
    emit({"versions": ask("versions"), "seed": seed})
    reverse = zone == a.ZONES[1]
    cases = list(a.CASES)
    if reverse:
        cases.reverse()
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for i, case in enumerate(cases):
                emit(
                    {
                        "finished": trial(
                            call, case, reverse, server, "prime" if i == 0 else "return"
                        )
                    }
                )
        finally:
            server.shutdown()
            thread.join(timeout=2)
    emit({"orders": call("end")[0]})


if __name__ == "__main__":
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with patch.object(store, "series", series):
        for zone in a.ZONES:
            store.measure(zone)

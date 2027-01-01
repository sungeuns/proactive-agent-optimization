"""Two measured loopback hops in the isolated temporary shop. No external addresses."""

import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread
from unittest.mock import patch

from tools import offerwatch_renew_freshgroup as fg

from . import catch_renew_changepass_live as old
from . import catch_renew_freshgroup_cases as plan
from . import catch_renew_wave_live as wave
from .catch_renew_wave_live import MS, NS, need, query, sleep_until, stamp


class Loop(ThreadingTCPServer):
    request_queue_size = 256


class Port(StreamRequestHandler):
    def handle(self):
        t = NS()
        raw = self.rfile.read(1024)
        rev = self.server.inputs[raw]
        body, info = self.server.serve(rev)
        self.server.reports[self.client_address[1]] = [t, *info, NS()]
        self.wfile.write(plan.headers(len(body)) + body)


def serve_wave(
    server, workers, ctx, desks, market, scene, method, ids, devices, prior, rev, final
):
    events = []
    objects = []
    source_ids = {}
    control = method in ("proof", "ttl")
    partition = method == "keyed"
    compact = method not in ("alone", "shared")
    active = scene == "burst" and final
    drop = [True] if scene == "lost" and final else []

    def source(scope):
        if final and control:
            saved = prior[1]
            if method == "proof":
                record = old.read(ctx, "proof")
                events.append(record)
                head = record["result"]
                if head["revision"] == saved.revision:
                    quote = fg.Quote(scope, saved.revision, head["at"], saved.totals)
                    objects.append(quote)
                    source_ids[id(quote)] = record["start"]
                    return quote
            elif saved.fresh(stamp()):
                return saved
        q, values = query(ctx, "full", list(plan.SKUS))
        events.append(q)
        if drop:
            drop.pop()
            q["discarded"] = True
            q, values = query(ctx, "full", list(plan.SKUS))
            events.append(q)
        quote = fg.Quote(scope, rev, q["result"]["at"], tuple(values.values()))
        objects.append(quote)
        source_ids[id(quote)] = q["start"]
        return quote

    group = fg.Group(market, source, by_revision=partition)

    def serve(base):
        previous = prior.get(base if compact else 1) if final else None
        begin = NS()
        if method == "alone":
            current = source(market)
        else:
            generation, current = group.fetch(previous)
            need(group.current(generation, current))
        t = NS()
        blob = fg.payload(current, previous, compact=compact)
        return blob, [begin, source_ids.get(id(current), 0), t]

    server.serve = serve
    server.inputs = {
        plan.request(r): r for r in (list(prior) if final and compact else [0])
    }
    server.reports = {}
    start = NS() + 65 * MS
    stop = start + 700 * MS

    def client(i):
        previous = devices.get(i)
        base = previous.revision if previous and compact else 0
        packet = plan.request(base)
        sleep_until(start)
        begin = NS()
        with socket.create_connection(server.server_address, timeout=24) as sock:
            port = sock.getsockname()[1]
            sock.sendall(packet)
            sock.shutdown(socket.SHUT_WR)
            with sock.makefile("rb") as file:
                response = file.read(32768)
        data = response.split(b"\r\n\r\n", 1)[1]
        need(response == plan.headers(len(data)) + data)
        current = fg.receive(market, data, previous)
        t = NS()
        sent = None
        if active and i < 8:
            sku = plan.focus(i)
            price = current.totals[plan.SKUS.index(sku)]
            if price is not None and price <= 100000 and NS() < stop:
                need(price == wave.plan.PRICES[sku] + 4000)
                sent = [NS(), desks[i].send(sku, 750), NS()]
        row = [
            i,
            begin,
            *server.reports[port],
            t,
            len(packet),
            len(response),
            len(data),
            current.at,
            current.revision,
            current.tag(),
            fg.unpack(data)[3],
            sent,
        ]
        return row, current

    if active:
        need(all(s.state() == "blank" for s in desks))
        sampling = workers.submit(old.observe, desks, start)
    answers = list(workers.map(client, ids))
    frames = sampling.result() if active else []
    if active:
        need(all(s.state() == "blank" for s in desks))
    if not final:
        prior[rev] = max((a[1] for a in answers), key=lambda r: r.at)
        for row, quote in answers:
            need(quote.tag() == prior[rev].tag())
            devices[row[0]] = quote
    return {
        "start": start,
        "finish": NS(),
        "events": sorted(events, key=lambda q: q["result"]["at"]),
        "clients": [a[0] for a in answers],
        "frames": frames,
    }


def run(ctx, desks, pool, scene, method, rep):
    ask = ctx[0]
    sale = ask("shelf", op="clock", **wave.plan.settings("plain", 30))
    until = (sale["base"] + 30) * 1000
    entries = {}
    for fmt in ("html", "json"):
        data, ends, _ = wave.plan.feed.read(sale, fmt, True)
        need(list(ends) == list(plan.SKUS) and set(ends.values()) == {until})
        need(
            all(x["price"] == wave.plan.PRICES[x["sku"]] + 4000 for x in data["items"])
        )
        entries[fmt] = tuple(item["price"] for item in data["items"])
    assignments = [plan.fmt(i, rep) for i in range(plan.SIZES[scene])]
    market = fg.Market("shop", "04524", "G1", plan.SKUS, until)
    devices = {}
    prior = {}
    stages = []
    marks = []
    changes = []
    with (
        Loop(("127.0.0.1", 0), Port) as server,
        ThreadPoolExecutor(max_workers=65) as workers,
    ):
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            for final in (False, True):
                for j, ids in enumerate(plan.stages(scene, final)):
                    rev = (1 if scene == "quiet" else 5) if final else j + 1
                    if not final and j:
                        config = wave.plan.settings("plain", 30)
                        config["prices"] = {**config["prices"], "OW-08": 95000 + j}
                        changes.append(ask("shelf", op="change", **config))
                    if final and j == 0 and scene != "quiet":
                        changes.append(
                            ask("shelf", op="change", **wave.plan.settings("risk", 30))
                        )
                    if method == "proof" and (
                        not final or (not j and scene not in ("quiet", "silent"))
                    ):
                        marks.append(old.read(ctx, "mark", rev=rev))
                    if final and j:
                        time.sleep(0.15)
                    wave_data = serve_wave(
                        server,
                        workers,
                        ctx,
                        desks,
                        market,
                        scene,
                        method,
                        ids,
                        devices,
                        prior,
                        rev,
                        final,
                    )
                    if not final and j == 0:
                        for device in ids:
                            need(entries[assignments[device]] == devices[device].totals)
                    stages.append(wave_data)
        finally:
            server.shutdown()
            thread.join()
    need(stamp() < until)
    print(
        scene,
        method,
        [len(w["events"]) for w in stages],
        int((stages[-1]["finish"] - stages[0]["start"]) / MS),
        file=sys.stderr,
        flush=True,
    )
    return {
        "scene": scene,
        "method": method,
        "sale": sale,
        "changes": changes,
        "marks": marks,
        "formats": assignments,
        "waves": stages,
    }


def main(mode):
    extra = (
        Path(__file__)
        .with_name("catch_renew_freshgroup.php")
        .read_text()
        .removeprefix("<?php")
    )
    original = Path.read_text

    def custom(path, *a, **kw):
        raw = original(path, *a, **kw)
        if path == wave.HERE / "catch_renew_wave.php":
            return "<?php" + extra + raw.removeprefix("<?php")
        return raw

    def trial(ctx, desks, pool, *args):
        if mode == "smoke":
            return [
                run(ctx, desks, pool, s, m, False)
                for s, m in [
                    ("split", "local"),
                    ("burst", "proof"),
                    ("burst", "alone"),
                    ("burst", "ttl"),
                ]
            ]
        return run(ctx, desks, pool, *args)

    with (
        patch.object(Path, "read_text", custom),
        patch.object(wave, "benchmark", old.bench),
        patch.object(wave, "trial", trial),
        patch.object(wave.plan, "matrix", plan.matrix),
    ):
        wave.main(mode)


if __name__ == "__main__":
    main(sys.argv[1])

"""After the watcher restarts, edit a local sale and let eight real HTTP readers react."""

import argparse
import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import publish
from tools.notice_changes import page, tag

from .blind import ms
from .fresh import BUYER, cart
from .fresh_buyer import KEYS
from .fresh_origin import process, rpc
from .prices import require
from .probe import ROOT, seed, tick
from .reader import SKU
from .recheck_reader import LANES
from .screen import Session
from .start_trial import observe, stamp
from .updates import grade_inboxes
from .zone_trial import serve

REPORT = ROOT / "results/woo-recheck.json"
CASES = (
    ("stable", ()),
    ("early", ((700, 3),)),
    ("late", ((700, 11),)),
    ("early", ((2700, 5),)),
    ("late", ((2700, 11),)),
    ("early", ((4700, 6),)),
    ("late", ((4700, 11),)),
    ("late", ((6500, 10),)),
    ("twice", ((700, 10), (2700, 5))),
    ("twice", ((700, 3), (1700, 11))),
    ("twice", ((700, 10), (7400, 9))),
    ("three", ((700, 10), (1400, 11), (2700, 5))),
    ("shipping", ((700, 5),)),
    ("revoked", ((700, 5),)),
    ("cancel", ((2700, None),)),
)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        server = self.server
        url = self.path.removesuffix("?wait=6")
        if (
            url not in ("/notice", "/offer")
            or self.headers.get("Host") != f"127.0.0.1:{server.server_port}"
        ):
            self.send_error(404)
            return
        prior = self.headers.get("If-None-Match")
        with server.changed:
            if url != self.path and prior:
                server.changed.wait_for(
                    lambda: server.pages[url][0] != prior, timeout=6
                )
            token, data = server.pages[url]
        self.send_response(304 if token == prior else 200)
        self.send_header("ETag", token)
        self.send_header("Cache-Control", "no-cache")
        if token != prior:
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if token != prior:
            self.wfile.write(data)


class Origin(ThreadingHTTPServer):
    request_queue_size = 16

    def replace(self, when):
        with self.changed:
            docs = {
                url: page(SKU, when, typed=url == "/offer")
                for url in ("/notice", "/offer")
            }
            self.pages = {k: (tag(doc), doc.encode()) for k, doc in docs.items()}
            at = ms()
            self.changed.notify_all()
            return at


@contextmanager
def host():
    with Origin(("127.0.0.1", 0), Handler) as server:
        server.changed = threading.Condition()
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}
        )
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=3)


def change(ask, server, origin, delay, offset, price):
    if delay is not None:
        tick(origin + delay / 1000)
    before = ms()
    if offset is None:
        result = ask("discovery", op="cancel")
        require(result == {"cancelled": True}, "Not cancelled")
        when = None
    else:
        start = origin + offset
        result = ask(
            "discovery", op="schedule", first=start, end=start + 4, price=price
        )
        require(result == {"alarm": start, "end": start + 4}, "Store schedule missed")
        when = stamp(result["alarm"])
    saved = ms()
    return {
        "delay": delay,
        "before": before,
        "saved": saved,
        "store": result,
        "published": server.replace(when),
    }


def edit(ask, server, origin, changes, price):
    return [
        change(ask, server, origin, delay, offset, price) for delay, offset in changes
    ]


def trial(ask, product, screens, pool, spec, *, reserve=False):
    case, changes = spec
    actual = changes[-1][1] if changes and case != "cancel" else 7
    price = 99999 if case == "shipping" else 100000
    with TemporaryDirectory(prefix="ow-refresh-") as tmp, ExitStack() as stack:
        initial = cart(ask, product)[1]
        require(initial[2] == 140000, "Unexpected initial price")
        subprocess.run([*BUYER, tmp, str(initial[2])], cwd=ROOT, check=True, timeout=12)
        enrolled = ms()
        origin = enrolled // 1000 + 3
        base = origin * 1000
        server = stack.enter_context(host())
        first = change(ask, server, origin, None, 7, price)
        command = [
            sys.executable,
            "-B",
            "-m",
            "optional.woo.recheck_reader",
            tmp,
            str(server.server_port),
        ]
        prime = json.loads(
            subprocess.check_output([*command, "first"], cwd=ROOT, timeout=10)
        )
        reader = stack.enter_context(
            process([*command, str(base), *(["reserve"] if reserve else [])])
        )
        require(json.loads(reader.stdout.readline()) == prime, "Restart drift")
        buyer = stack.enter_context(
            process(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    "from pathlib import Path; from optional.woo.updates_reader import follow; import sys; follow(Path(sys.argv[1]))",
                    tmp,
                ]
            )
        )
        require(
            json.loads(buyer.stdout.readline()) == {"ready": True},
            "Missing registration",
        )
        ready = ms()
        require(ready < base, "Initial setup too slow")
        screens.start(origin, KEYS, coverage_ms=15500)
        updates = pool.submit(edit, ask, server, origin, changes, price)
        truth = pool.submit(observe, ask, product, origin + actual, origin + actual + 4)
        revoked = None
        rows = []
        finished = []
        tick(origin)
        while ms() < base + 15000:
            if case == "revoked" and revoked is None and ms() >= base + 1250:
                require(rpc(buyer, "revoke") == {"active": 0}, "Revocation failed")
                finished = list(KEYS)
                revoked = ms()
            signals = rpc(reader, finished)
            if signals:
                before = ms()
                hints = {k: int(k in signals) for k in KEYS}
                orders, receipts, issued = serve(
                    ask, product, buyer, pool, screens, hints
                )
                rows.append(
                    {
                        "signals": signals,
                        "from": before,
                        "to": ms(),
                        "carts": orders,
                        "receipts": receipts,
                        "issued": issued,
                    }
                )
                finished.extend(receipts)
            tick((ms() + 40) / 1000)
        log = rpc(reader, "end")
        history = [first, *updates.result()]
        reference = truth.result()
        middle = 140000 if case == "cancel" else 104999 if case == "shipping" else 90000
        require(
            [x[2] for x in reference] == [140000, middle, middle, 140000],
            "Cart oracle mismatch",
        )
        eligible = middle <= 100000 and revoked is None
        tick(origin + 15.5)
        traces = screens.finish(
            start=actual * 1000, end=(actual + 4) * 1000, eligible=eligible
        )
        grade_inboxes(Path(tmp), rows, revoked)
        ask("discovery", op="end")
        return {
            "spec": spec,
            "initial": initial,
            "enrolled": enrolled,
            "base": base,
            "ready": ready,
            "history": history,
            "prime": prime,
            "reads": log,
            "revoked": revoked,
            "start": actual,
            "oracle": reference,
            "eligible": eligible,
            "rows": rows,
            "screens": traces,
        }


RESERVE_REPORT = ROOT / "results/woo-reserve.json"
RESERVE_LANES = LANES[:2] + ("reserve", "reserve_offer") + LANES[4:]
RESERVE = (
    ("three", ((700, 10), (1400, 11), (2700, 5))),
    ("early", ((350, 1),)),
    ("three", ((400, 10), (900, 11), (1500, 2))),
    ("three", ((700, 10), (1600, 11), (4600, 6))),
    ("twice", ((700, 10), (7400, 11))),
    ("twice", ((600, 10), (2700, 4))),
    ("four", ((700, 10), (2200, 11), (4300, 8), (6500, 7))),
    ("three", ((700, 10), (1400, 5), (2800, 11))),
)


def run(save, *, reserve=False):
    from .runtime import store

    cases, lanes, dest, progress = (
        (RESERVE, RESERVE_LANES, RESERVE_REPORT, "reserve")
        if reserve
        else (CASES, LANES, REPORT, "recheck")
    )
    with (
        store(bytecode=True) as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(12) as pool,
    ):
        product = seed(ask)
        screens = Session(stack)
        data = {"lanes": lanes, "versions": ask("versions"), "trials": []}
        for spec in cases:
            row = trial(ask, product, screens, pool, spec, reserve=reserve)
            data["trials"].append(row)
            print(
                spec,
                " ".join(
                    k + ":" + r["score"]["outcome"] for k, r in row["screens"].items()
                ),
                flush=True,
            )
            screens.screens.append(screens.screens.pop(0))
            if save:
                publish(
                    ROOT / f"artifacts/{progress}-progress.json",
                    json.dumps(data).encode(),
                )
        data["orders"] = ask("orders")["count"]
        require(not data["orders"], "Unexpected order")
        if save:
            publish(
                dest,
                (
                    json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
                ).encode(),
            )
        return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--reserve", action="store_true")
    args = parser.parse_args()
    run(args.save, reserve=args.reserve)

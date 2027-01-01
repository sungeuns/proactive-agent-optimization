"""Local mail and isolated cart checks with exact SKU and amount on private screens."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore, Thread

from optional.fresh_panel import (
    KEYS,
    PLAN,
    PROGRESS,
    RESULT,
    SECONDS,
    approval,
    data,
    mail,
    process,
    publications,
    sku,
)
from optional.inbox_lab import PIN, lab
from optional.native_display import PANEL
from optional.native_trials import now, publish
from optional.variant_panel import label
from pao.core import Agent, require
from pao.demo import offer
from tools import variants
from tools.basket_choice import estimate, verify_quote

from .fresh_store import lab as fresh_store
from .inbox_transport import checkpoint, fetch, ids, select
from .pool_trial import clock
from .receipt_trial import wait
from .rule_mail import body_of, send
from .rule_pixels import Separate
from .screen import encode
from .skill_trial import compact


class Monitors(Separate):
    def prepare(self):
        badges = {}
        for mode, _, i in PLAN:
            amount = 95000 if mode == "deep" else 90000
            badges[label(sku(i), amount)] = (
                f"OfferWatch   /   {sku(i)}",
                f"배송비와 쿠폰 적용   {amount:,}원",
            )
        PANEL.update(badges)

        def prepare_one(screen):
            blank = screen.stable()
            for key in sorted(badges):
                ref = screen.send(key)
                pixels = screen.stable(blank)
                require(pixels not in screen.templates)
                screen.templates[pixels] = key
                screen.close(ref)
                require(screen.stable(pixels) == blank)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(prepare_one, self.screens))

    def score(self, released, t, truth, receipts):
        self.thread.join(timeout=2)
        require(not self.thread.is_alive())
        if self.error:
            raise self.error
        labels = {}
        for i, (key, trace) in enumerate(zip(KEYS, self.traces, strict=True)):
            labels[key] = encode(trace)["states"]
            r = receipts[key]
            exact = (
                label(r["sku"], r["total"])
                if r and truth.get(r["sku"]) == r["total"]
                else None
            )
            self.traces[i] = [
                [
                    ms,
                    raw
                    if raw in ("blank", "unknown")
                    else "exact"
                    if raw == exact
                    else "wrong",
                ]
                for ms, raw in trace
            ]
        return labels, self.finish(start=released, end=t, eligible=bool(truth))


def inbox(box, index, base, anchor, handle):
    valid, last = anchor
    wait(base, -1000)
    with box.connect(index) as conn:
        _, v = select(conn)
        require(v == valid and not ids(conn, last))
        ready = now() - base
        require(ready < 0)
        while now() - base < 10000:
            with conn.idle(duration=0.4) as stream:
                for event, _ in stream:
                    if event == "EXISTS":
                        break
            new = ids(conn, last)
            if not new:
                continue
            (uid,) = new
            raw = fetch(conn, uid)
            arrival = now() - base
            body = body_of(index, raw)
            decision = handle(body)
            return dict(
                ready=ready, arrival=arrival, inbox=len(raw), body=body, **decision
            )
    raise RuntimeError("No local message")


class Published(BaseHTTPRequestHandler):
    def do_GET(self):
        require(self.path == "/SIZE")
        raw = self.server.payload
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


def origin(stack):
    host = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Published))
    th = Thread(target=host.serve_forever, daemon=True)
    th.start()
    stack.callback(th.join, 3)
    stack.callback(host.shutdown)
    return host


def register(home, old, case):
    state = {}
    expiry = clock() + 600
    for key in KEYS:
        path = home / (key + ".db")
        agent = Agent(path, clock)
        grants = {}
        denied = []
        for i, v in enumerate(old["items"], 1):
            name = v["sku"]
            total = estimate(v["price"], 10000, old["terms"])["use"]
            initial = offer(1, total, sku=name, stock=v["stock"])
            wid = agent.propose(
                initial,
                "private",
                approved=True,
                ceiling=100000,
                kind="price" if v["stock"] else "restock",
                expires=expiry,
            )
            require(agent.decide(wid, initial, 1, "1", activate=True) == "duplicate")
            if case[0] == "revoked" and case[2] == i:
                agent.revoke(wid)
            if agent.watch(wid)["state"] == "active":
                grants[name] = (wid, approval(i, expiry))
            else:
                denied.append(name)
        require(denied == ([sku(case[2])] if case[0] == "revoked" else []))
        state[key] = (path, grants)
    return state


def trial(n, box, ask, pids, phones, home, server):
    case = PLAN[n]
    mode, steps, target = case
    t = SECONDS * 1000
    quota = t - 240
    capacity = BoundedSemaphore(7)
    draft = data(case)
    initial = ask("fresh", op="apply", records=draft[:1])
    require(initial == draft[:1])
    state = register(home, initial[0], case)
    anchors = [checkpoint(box, i) for i in range(len(KEYS))]
    epoch = clock() + 3
    base = epoch * 1000
    deadline = epoch + SECONDS
    phones.start(epoch, KEYS, coverage_ms=t)

    def ms():
        return now() - base

    def cart(name):
        start = ms()
        raw = ask(
            "rest", id=pids["parent"], variation_id=pids["ids"][name], coupon="save10"
        )
        end = ms()
        verify_quote(
            raw,
            name,
            raw["total"] - raw["shipping"] + raw["discount"],
            10000,
            "required",
        )
        return {"sku": name, "start": start, "end": end, "quote": raw}

    def handle(key, i, body):
        downloads = []
        path, grants = state[key]
        active = {s: q[1] for s, q in grants.items()}

        def reload():
            start = ms()
            c = HTTPConnection(*server.server_address, timeout=3)
            try:
                c.request("GET", "/SIZE")
                res = c.getresponse()
                require(res.status == 200)
                payload = res.read(65536).decode("ascii")
                downloads.append([start, ms(), len(payload)])
                return variants.parse(payload)
            finally:
                c.close()

        status, doc, targets = process(key, body, prior, active, reload)
        at = ms()

        def check(name):
            agent = Agent(path, clock)
            sid, _ = grants[name]
            require(agent.watch(sid)["state"] == "active")
            queued = ms()
            with capacity:
                if ms() >= quota:
                    return None
                call = cart(name)
            call["queued"] = queued
            price = call["quote"]["total"]
            snap = offer(doc["revision"], price, sku=name, until=deadline)
            decision = (
                "slow"
                if ms() >= quota
                else agent.decide(sid, snap, doc["revision"], "news")
            )
            commit = ms()
            if decision == "recorded" and commit < quota:
                require(phones.sent[key] is None)
                phones.sent[key] = ms()
                phones.screens[i].send(label(name, price), timeout=130)
            again = (
                None
                if decision == "slow"
                else Agent(path, clock).decide(sid, snap, doc["revision"], "news")
            )
            return call | {"status": decision, "commit": commit, "repeat": again}

        with ThreadPoolExecutor(5) as carts:
            calls = list(carts.map(check, targets))
        return {
            "status": status,
            "at": at,
            "downloads": downloads,
            "targets": targets,
            "calls": calls,
        }

    def announce(key, j):
        start = ms()
        body = mail(key, history)
        made = ms()
        (sent,) = send(box, j, base, [(0, body)])
        return [start, made, *sent[1:]]

    def reset():
        wait(base, t)
        high = data(("drop", 1, 1))[0]
        require(ask("fresh", op="apply", records=[high]) == [high])
        return ms()

    def control():
        wait(base, 1500)
        return cart(sku(target))

    with ThreadPoolExecutor(22) as pool:
        readers = {}
        for i, key in enumerate(KEYS):
            j = (n + i) % 8
            readers[key] = pool.submit(
                inbox,
                box,
                j,
                base,
                anchors[j],
                lambda body, k=key, idx=i: handle(k, idx, body),
            )
        end = pool.submit(reset)
        wait(base)
        began = ms()
        records = initial + ask("fresh", op="apply", records=draft[1:])
        released = ms()
        require(records == draft)
        reference = pool.submit(control)
        snapshots = publications(records, deadline)
        prior = None if mode == "cold" else snapshots[0]
        history = snapshots[: steps + 1]
        server.payload = variants.render(snapshots[-1]).encode("ascii")
        ready = ms()
        require(ready < quota)
        writers = {}
        for i in range(8):
            idx = (i + 2 * n) % 8
            key = KEYS[idx]
            writers[key] = pool.submit(announce, key, (idx + n) % 8)
        sent = {k: f.result() for k, f in writers.items()}
        read = {k: f.result() for k, f in readers.items()}
        control_quote = reference.result()
        reset_at = end.result()
    require(released <= control_quote["start"] <= control_quote["end"] < t)
    price = control_quote["quote"]["total"]
    truth = {sku(target): price} if price <= 100000 and mode != "revoked" else {}
    receipts = {}
    for k, (path, _) in state.items():
        values = Agent(path, clock).receipts()
        require(len(values) <= 1)
        receipts[k] = {x: values[0][x] for x in ("sku", "total")} if values else None
    labels, screens = phones.score(released, t, truth, receipts)
    after = cart(sku(target))
    require(after["quote"]["total"] == 140000 and ask("orders") == {"count": 0})
    return {
        "n": n,
        "case": list(case),
        "deadline": deadline,
        "began": began,
        "released": released,
        "records": records,
        "ready": ready,
        "sent": sent,
        "read": read,
        "control": control_quote,
        "reset": reset_at,
        "after": after,
        "screens": screens,
        "labels": labels,
        "unknown": phones.errors,
        "receipts": receipts,
        "orders": 0,
    }


def run(smoke):
    require(smoke or not RESULT.exists())
    data = (
        json.loads(PROGRESS.read_bytes())
        if PROGRESS.exists() and not smoke
        else {"smtp": PIN, "rows": []}
    )
    rows = data["rows"]
    plan = (0, 20, 26) if smoke else range(len(PLAN))
    require([r["case"] for r in rows] == [list(PLAN[i]) for i in plan[: len(rows)]])
    with ExitStack() as stack, lab(8) as box, fresh_store() as ask:
        require(data.setdefault("versions", ask("versions")) == ask("versions"))
        ask("seed", items=[], before_coupon=True)
        pids = ask("fresh", op="create")
        server = origin(stack)
        phones = Monitors(stack)
        phones.prepare()
        step = len(rows) % 8
        phones.screens = phones.screens[step:] + phones.screens[:step]
        for n in plan[len(rows) :]:
            with TemporaryDirectory() as folder:
                row = trial(n, box, ask, pids, phones, Path(folder), server)
            phones.screens.append(phones.screens.pop(0))
            rows.append(row)
            if not smoke:
                publish(PROGRESS, compact(data))
            print(
                n,
                row["case"][0],
                row["ready"],
                [
                    (
                        k,
                        len(v["targets"]),
                        row["screens"][k]["score"]["outcome"],
                    )
                    for k, v in row["read"].items()
                ],
                len(row["unknown"]),
                flush=True,
            )
    if not smoke:
        with RESULT.open("xb") as out:
            out.write(compact(data) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    m = cli.add_mutually_exclusive_group(required=True)
    m.add_argument("--smoke", action="store_true")
    m.add_argument("--measure", action="store_true")
    run(cli.parse_args().smoke)

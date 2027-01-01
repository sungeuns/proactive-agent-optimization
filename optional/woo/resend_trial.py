"""After the first send, change an issued campaign. Local shop, mail and HTTP only."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore, Thread

from optional import resend_lag as lag
from optional.inbox_lab import PIN, lab
from optional.native_trials import now, publish
from optional.perk_panel import CEILING, PRICE, SKU, badge
from optional.resend_panel import (
    KEYS,
    PLAN,
    PROGRESS,
    RESULT,
    SECONDS,
    candidates,
    channel,
    grant,
    mail,
    notice,
)
from optional.variant_panel import utc
from pao.core import Agent, require
from pao.demo import offer
from tools import perks, resend
from tools.basket_choice import verify_quote

from .inbox_transport import checkpoint, ids, select
from .perk_store import lab as commerce
from .perk_trial import Monitors
from .pool_trial import clock
from .receipt_trial import wait
from .rule_mail import body_of, fetch_many, send
from .skill_trial import compact


@contextmanager
def public_page():
    class Serve(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path, tag, body = self.server.page
            require(self.path == path)
            status = (
                503
                if not body
                else 304
                if self.headers.get("If-None-Match") == tag
                else 200
            )
            data = body if status == 200 else b""
            self.send_response(status)
            self.send_header("Cache-Control", "no-cache")
            if tag:
                self.send_header("ETag", tag)
            if status != 304:
                self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Serve) as srv:
        thread = Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield srv
        finally:
            srv.shutdown()
            thread.join()


def fetch_page(server, record, ms):
    client = HTTPConnection(*server.server_address, timeout=3)
    etag = resend.tag(record)
    start = ms()
    try:
        client.request("GET", "/" + record[0], headers={"If-None-Match": etag})
        response = client.getresponse()
        body = response.read().decode("ascii")
        header = response.getheader("ETag")
        status = response.status
    finally:
        client.close()
    end = ms()
    if status == 200:
        seen = resend.parse(body)
        require(header == resend.tag(seen))
        record = resend.choose([record, seen])
    else:
        require(
            not body
            and ((status == 304 and header == etag) or (status == 503 and not header))
        )
    return record, {
        "start": start,
        "end": end,
        "status": status,
        "sent": etag,
        "received": header,
        "body": body,
    }


def trial(n, box, ask, pid, phones, server, home, delayed=False, *, mapping=None):
    keys = lag.LANES if delayed else KEYS
    case = (lag.GRID if delayed else PLAN)[n]
    if mapping:
        require(not delayed)
        keys, case = mapping.keys, mapping.case
    kind = case[0]
    quota = SECONDS * 1000 - 240
    anchors = [checkpoint(box, (n + i) % 8) for i in range(8)]
    capacity = BoundedSemaphore(7)
    approved = {}

    def reopen(k):
        return Agent(home / (k + ".db"), clock)

    epoch = clock() + 5
    base = epoch * 1000
    deadline = epoch + SECONDS
    local = grant(n, ("add", "ok") if delayed and kind != "revoked" else case, epoch)
    codes = local["approval"]["allowed"]
    docs = lag.make(case, deadline) if delayed or mapping else notice(case, deadline)
    updates, page = ([], 1) if delayed or mapping else channel(case)
    if mapping:
        updates, page = ([2] if len(docs) > 1 else []), 0

    def ms():
        return now() - base

    for key in keys:
        a = reopen(key)
        base_offer = offer(1, PRICE, sku=SKU)
        sid = a.propose(
            base_offer,
            "private",
            approved=True,
            ceiling=CEILING,
            kind="price",
            expires=epoch + 500,
        )
        require(a.decide(sid, base_offer, 1, "init", activate=True) == "duplicate")
        approved[key] = sid

    def cart(code):
        start = ms()
        raw = ask("rest", id=pid, coupon=code)
        end = ms()
        if raw["status"] == "ready":
            verify_quote(raw, SKU, PRICE, raw["discount"], "required")
        else:
            require(raw["status"] == "coupon_rejected")
        return {"code": code, "start": start, "end": end, "quote": raw}

    def issue(doc, later):
        start = ms()
        result = ask(
            "perk", op="issue", coupons=doc["coupons"], later=later, until=deadline
        )
        require(
            all(
                result[k] == doc[k]
                for k in ("price", "shipping", "threshold", "coupons")
            )
        )
        if mapping:
            mapping.capture(ask, pid, result, doc, clock())
        return [start, ms()], result["ids"]

    def dispatch(i, versions):
        key = keys[i]
        issue_mail = mapping.mail if mapping else mail
        payload = mapping.messages if mapping and key != "manual" else docs
        return send(
            box,
            (n + i) % 8,
            base,
            [(v, issue_mail(n, key, payload, v)) for v in versions],
        )

    def process(i):
        key = keys[i]
        j = (n + i) % 8
        wait(base)
        started = ms()
        agent = reopen(key)
        sid = approved[key]
        active = agent.watch(sid)["state"] == "active"
        require(active != local["revoked"])
        bodies = []
        sizes = []
        public = None
        order = None
        targets = []
        if active:
            valid, last = anchors[i]
            with box.connect(j) as conn:
                require(select(conn)[1] == valid)
                incoming = ids(conn, last)
                require(incoming)
                for raw in fetch_many(conn, incoming):
                    bodies.append(body_of(j, raw))
                    sizes.append(len(raw))
            records = [
                mapping.decode(key, body)
                if mapping
                else resend.parse(body, key == "typed")
                for body in bodies
            ]
            current = (
                records[-1]
                if key in ("last", "typed") and not (mapping and mapping.paired)
                else resend.choose(records)
            )
            if key in ("page", "merge", "retry"):
                current, public = fetch_page(server, current, ms)
            if delayed and key in lag.TIMES:
                public = []
                for at in lag.TIMES[key]:
                    wait(base, at)
                    current, response = fetch_page(server, current, ms)
                    public.append(response)
                    if current[1] > 1:
                        break
            order = current[1]
            select_codes = lag.pick if delayed else candidates
            if mapping:
                select_codes = mapping.pick
            targets = select_codes(key, local, current, utc(clock()))
        at = ms()

        def check(code):
            require(active and code in codes)
            queued = ms()
            with capacity:
                if ms() >= quota:
                    return None
                return {"queued": queued, **cart(code)}

        def good(c):
            return (
                c is not None
                and c["quote"]["status"] == "ready"
                and c["quote"]["total"] <= CEILING
            )

        if key == "all":
            with ThreadPoolExecutor(3) as pool:
                calls = list(pool.map(check, targets))
        else:
            calls = []
            for code in targets:
                calls.append(check(code))
                if good(calls[-1]) or calls[-1] is None:
                    break
        winners = [x for x in calls if good(x)]
        chosen = commit = repeat = None
        decision = "revoked" if not active else "no_match"
        if winners and ms() < quota:
            winner = min(winners, key=lambda x: x["quote"]["total"])
            amount = winner["quote"]["total"]
            coupon = winner["code"]
            snap = offer(2, amount, sku=SKU, until=perks.stamp(current[2]["until"]))
            decision = agent.decide(sid, snap, 2, coupon)
            commit = ms()
            if decision == "recorded":
                chosen = coupon
                if commit < quota:
                    phones.sent[key] = ms()
                    phones.screens[i].send(badge(coupon, amount), timeout=130)
            repeat = reopen(key).decide(sid, snap, 2, coupon)
        elif ms() >= quota:
            decision = "slow"
        return {
            "start": started,
            "mail": bodies,
            "sizes": sizes,
            "http": public,
            "revision": order,
            "at": at,
            "targets": targets,
            "calls": calls,
            "commit": commit,
            "decision": decision,
            "chosen": chosen,
            "replay": repeat,
        }

    def reset():
        wait(base, SECONDS * 1000)
        require(
            ask("perk", op="stop", ids=campaign_ids) == {"draft": len(campaign_ids)}
        )
        return ms()

    phones.start(epoch, keys, coverage_ms=SECONDS * 1000)
    with ThreadPoolExecutor(16) as pool:
        first, campaign_ids = issue(docs[0], "none")
        sent = dict(
            zip(keys, pool.map(lambda i: dispatch(i, [1]), range(8)), strict=True)
        )
        change = None
        if len(docs) > 1:
            change, again = issue(docs[1], "spent" if kind == "spent" else "none")
            require(again == campaign_ids)
        if updates:
            recipients = (
                mapping.follow if mapping else set(keys) - {"first", "page", "all"}
            )
            jobs = {
                k: pool.submit(dispatch, i, updates)
                for i, k in enumerate(keys)
                if k in recipients
            }
            for k, v in jobs.items():
                sent[k].extend(v.result())
        listing = mail(n, "page", docs, page) if page else ""
        listing_data = (
            "/" + local["campaign"],
            resend.tag(resend.parse(listing)) if listing else None,
            listing.encode(),
        )
        if server:
            server.page = listing_data
        revoked = None
        if local["revoked"]:
            for k in keys:
                reopen(k).revoke(approved[k])
            revoked = ms()
        ready = ms()
        require(ready < 0)

        def replicate():
            delay = case[2]
            if delay == 0:
                return None
            fresh = mail(n, "page", docs, 2)
            version = (
                "/" + local["campaign"],
                resend.tag(resend.parse(fresh)),
                fresh.encode(),
            )
            wait(base, delay)
            start = ms()
            server.page = version
            return [start, ms()]

        replication = pool.submit(replicate) if delayed else None
        reset_task = pool.submit(reset)
        clients = {k: pool.submit(process, i) for i, k in enumerate(keys)}
        wait(base)
        with ThreadPoolExecutor(3) as controls:
            baseline = list(
                controls.map(cart, [x["code"] for x in docs[-1]["coupons"]])
            )
        read = {k: f.result() for k, f in clients.items()}
        finished = reset_task.result()
    require(all(0 <= v["start"] <= v["end"] < 4000 for v in baseline))
    truth = {
        x["code"]: x["quote"]["total"]
        for x in baseline
        if not local["revoked"]
        and x["code"] in codes
        and x["quote"]["status"] == "ready"
        and x["quote"]["total"] <= CEILING
    }
    receipts = {}
    for key in keys:
        evidence = reopen(key).receipts()
        require(len(evidence) <= 1)
        if evidence:
            (e,) = evidence
            receipts[key] = {
                "sku": e["sku"],
                "code": e["event_id"],
                "total": e["total"],
                "until": e["valid_until"],
            }
        else:
            receipts[key] = None
    labels, screens = phones.score(0, SECONDS * 1000, truth, receipts)
    after = cart("perk01")
    require(
        after["quote"]["status"] == "coupon_rejected" and ask("orders") == {"count": 0}
    )
    return {
        "n": n,
        **({"replica": replication.result()} if delayed else {}),
        "case": list(case),
        "deadline": deadline,
        "first": first,
        "change": change,
        "local": local,
        "revoked": revoked,
        "docs": docs,
        "sent": sent,
        "ready": ready,
        "read": read,
        "control": baseline,
        "after": after,
        "reset": finished,
        "screens": screens,
        "labels": labels,
        "receipts": receipts,
        "released": 0,
        "unknown": phones.errors,
        "orders": 0,
    }


def run(smoke, delayed=False):
    result, progress, plan_cases = (
        (lag.OUT, lag.STEP, lag.GRID) if delayed else (RESULT, PROGRESS, PLAN)
    )

    require(smoke or not result.exists())
    data = (
        json.loads(progress.read_bytes())
        if not smoke and progress.exists()
        else {"smtp": PIN, "rows": []}
    )
    rows = data["rows"]
    plan = (5, 18, 24) if smoke else range(len(plan_cases))
    require(
        [r["case"] for r in rows] == [list(plan_cases[i]) for i in plan[: len(rows)]]
    )
    with (
        ExitStack() as stack,
        lab(8) as box,
        commerce() as ask,
        public_page() as server,
    ):
        require(data.setdefault("versions", ask("versions")) == ask("versions"))
        pid = ask(
            "seed",
            items=[{"sku": SKU, "price": PRICE}, {"sku": "OTHER", "price": 90000}],
            before_coupon=False,
        )["ids"][SKU]
        require(ask("perk", op="prepare") == {"ready": True})
        phones = Monitors(stack)
        phones.prepare(lag.labels() if delayed else None)
        offset = len(rows) % 8
        phones.screens = phones.screens[offset:] + phones.screens[:offset]
        for n in plan[len(rows) :]:
            with TemporaryDirectory() as folder:
                entry = trial(n, box, ask, pid, phones, server, Path(folder), delayed)
            phones.screens.append(phones.screens.pop(0))
            rows.append(entry)
            if not smoke:
                publish(progress, compact(data))
            print(
                n,
                entry["case"],
                entry["ready"],
                [
                    (k, v["chosen"], entry["screens"][k]["score"]["outcome"])
                    for k, v in entry["read"].items()
                ],
                len(entry["unknown"]),
                flush=True,
            )
    if not smoke:
        with result.open("xb") as out:
            out.write(compact(data) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    m = cli.add_mutually_exclusive_group(required=True)
    m.add_argument("--smoke", action="store_true")
    m.add_argument("--measure", action="store_true")
    m.add_argument("--lag", action="store_true")
    opts = cli.parse_args()
    run(opts.smoke, opts.lag)

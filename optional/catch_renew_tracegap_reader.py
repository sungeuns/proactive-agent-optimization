"""Fresh agent. Issue correction requests before opening any private database."""

import json
import sqlite3
import sys
import time
from contextlib import closing
from http.client import HTTPConnection

from tools import offerwatch_renew_resume_device as device
from tools import offerwatch_renew_tracegap as gaps
from tools import offerwatch_renew_tracegap_board as board
from tools.offerwatch_renew_clock import parse_price

from . import catch_renew_tracegap_cases as design

feed = board.feed
need = gaps.need


def repair(rows, method, port):
    skipped = {}
    trace = []
    for i in range(4 if method == "adaptive" else 1):
        if method in ("once", "adaptive"):
            ask = gaps.plan(rows, skipped)
        elif method in ("missing", "all"):
            ask = [
                (k, r)
                for k, v in rows.items()
                for r in range(2, 6)
                if method == "all" or None in v[r - 1]
            ]
        else:
            break
        if not ask:
            break
        body = feed.u.pack(ask)
        started = time.time_ns()
        with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
            conn.request("POST", "/observations", body)
            reply = conn.getresponse()
            data = reply.read()
            need(reply.status == 200)
        ended = time.time_ns()
        trace.append([started, ended, body.decode(), data.decode()])
        for (k, r), obs in zip(ask, json.loads(data), strict=True):
            skipped.setdefault(k, set()).add(r)
            if obs is not None:
                rows[k][r - 1] = gaps.merge(rows[k][r - 1], obs)
    return trace


def main():
    db, port, fmt, method = sys.argv[1:]
    data = json.load(sys.stdin)
    prices = {}
    for k, text in data["prices"].items():
        unit, until = parse_price(text, fmt)
        need(until == data["until"])
        prices[k] = unit + 4000
    need(set(prices) == set(design.plan.SKUS))
    rows = gaps.parse(data["journal"].encode()) if method != "now" else {}
    trace = repair(rows, method, int(port))
    packet = None
    if method in design.SAFE:
        raw = board.project(
            gaps.render(rows), data["current"].encode(), data["issued"], data["until"]
        )
        packet = raw.decode()
    opened = time.time_ns()
    with closing(sqlite3.connect(db)) as c:
        state = json.loads(
            c.execute("SELECT body FROM local_watch WHERE id=1").fetchone()[0]
        )
    status = {}
    for k, w in sorted(state["watches"].items()):
        limit = w["cap"]
        if method == "now":
            outcome = "yes" if prices[k] <= limit else "no"
        else:
            h = rows[k]
            need(prices[k] == h[-1][0])
            if method == "block" and any(None in v for v in h):
                outcome = "hold"
            else:
                if method == "skip":
                    h = [v for v in h if None not in v]
                outcome = gaps.decision(h, limit)
        status[k] = outcome
    if packet:
        result = device.apply(db, "check", packet=raw, head=feed.marker(raw))
        need(
            [it["sku"] for it in result["items"]]
            == [k for k, v in status.items() if v == "yes"]
        )
    print(json.dumps([status, trace, packet, opened]))


if __name__ == "__main__":
    main()

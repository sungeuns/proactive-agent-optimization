"""Measure HTTP origin work, including all 304 headers. Local recipients use simulated quotes."""

import json
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstecho_http as http
from tools import offerwatch_renew_firstecho_trial as trial
from tools.offerwatch_renew_firstecho_share import Resource

ROOT = Path(__file__).resolve().parents[1]
echo, need = trial.echo, trial.need
SIZES = (1, 10, 100, 256)


def sources():
    paths = [
        Path(__file__),
        ROOT / "research/catch-renew-firstecho-share-plan.ko.md",
        *(
            ROOT / "tools" / ("offerwatch_renew_firstecho" + suffix + ".py")
            for suffix in ("", "_public", "_share", "_trial", "_http")
        ),
        Path(echo.app.__file__),
        Path(echo.public.signal.__file__),
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths}


def data():
    t = 1900000000
    return {
        "sku": "INBOX-0",
        "currency": "KRW",
        "rows": [
            [1, t, 95000, 5000, t + 120],
            [2, t + 10, 95000, 5001, t + 120],
            [3, t + 11, 95000, 5000, t + 120],
        ],
    }


class Host:
    def __init__(self, db, idx, doc):
        self.db = db
        self.idx = idx
        self.receipt = None
        now = doc["rows"][0][1] * 1000
        w = {
            "shop": "trial",
            "sku": doc["sku"],
            "enabled": True,
            "limit": 100000 + idx % 2,
            "until": now // 1000 + 120,
        }
        result = echo.run(
            db,
            {"op": "register", "mode": "json", "watch": w, "cart": trial.quote(doc)},
            timer=lambda: now,
        )
        need(result["action"] == "registered")

    def tick(self, read, doc, at, record):
        def handle(op, params):
            if op == "public":
                record["delivered"] += 1
                result = read(**params)
                record["local304"] += int(result["status"] == 304)
                return result
            if op == "cart":
                need(params == {"headers": {}})
                record["cart"] += 1
                return trial.quote(doc) | {"checked_ms": at}
            need(
                op == "show"
                and self.receipt is None
                and params["total"] == 100000
                and params["seq"] == 3
            )
            self.receipt = {
                "ticket": params["ticket"],
                "total": 100000,
                "seq": 3,
                "shown_ms": at,
            }
            record["shown"] += 1
            return self.receipt

        out = echo.run(self.db, {"op": "tick"}, handle, lambda: at)
        need((out["action"] == "done") == bool(self.receipt))


def sample(n, sharing):
    doc = data()
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        socket = folder / "s"
        initial = doc | {"rows": doc["rows"][:1]}
        hosts = [Host(folder / f"watch-{i}.db", i, initial) for i in range(n)]
        records = []
        with http.serve(socket) as origin:

            def fetch(style, match):
                msg, wire = http.get(socket, style, match)
                rec = records[-1]
                rec["get"] += 1
                rec["validations"] += int(msg["status"] == 304)
                rec["bytes"] += wire["sent"] + wire["received"]
                rec["body"] += wire["body"]
                return msg

            resource = Resource(fetch)
            for slot in range(1, 13):
                current = initial if slot <= 10 else doc
                origin.hint = echo.public.signal.publish(current)
                waiting = [
                    h for h in hosts if not h.receipt and not (slot == 1 and h.idx == 1)
                ]
                point = {
                    "slot": slot,
                    "delivered": 0,
                    "local304": 0,
                    "get": 0,
                    "validations": 0,
                    "bytes": 0,
                    "body": 0,
                    "cart": 0,
                    "shown": 0,
                }
                records.append(point)
                start = time.perf_counter_ns()
                read = resource.refresh() if sharing and waiting else fetch
                for h in waiting:
                    h.tick(read, current, (doc["rows"][0][1] + slot) * 1000, point)
                point["us"] = (time.perf_counter_ns() - start) // 1000
        need(all((h.idx % 2 == 0) == bool(h.receipt) for h in hosts))
    return {"n": n, "sharing": sharing, "points": records}


def order():
    for reverse in (False, True):
        for n in SIZES:
            for flag in (reverse, not reverse):
                yield n, flag


if __name__ == "__main__":
    print(
        json.dumps(
            {"sources": sources(), "results": [sample(*pair) for pair in order()]},
            indent=2,
        )
    )

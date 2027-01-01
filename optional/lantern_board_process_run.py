"""Restart an offline Python host for each phase. Only a private store and display."""

import multiprocessing
import sqlite3
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_board_watch as agent
from tools.lantern_cart import delivered

from . import lantern_board_digest_run as e
from .lantern_board_digest_run import lab, millis, require, run

CASES = ("new", "added", "existing", "denied", "revoked", "retry")
PLAN = "research/lantern-board-process-plan.ko.md"


def sources():
    return e.sources() | {
        f: e.sha(f)
        for f in (
            PLAN,
            "tools/lantern_board_watch.py",
            "optional/lantern_board_process_run.py",
        )
    }


def worker(path, watch, source, client, first, allowed):
    """No publisher reference, prior page or future coupon in the worker arguments."""
    reads = []
    carts = []
    start = millis()

    def fetch(url):
        require(url == source.path() and not reads, "Unexpected public read")
        log = e.fetch(client, source, "page")
        reads.append(log)
        return source.merchant, url, True, log["data"]

    def guest(code):
        require(
            not carts and lab.notice.CODE.fullmatch(code.upper()),
            "Unexpected candidate",
        )
        send = client.send

        def call(verb, url, headers, body=None):
            if url == lab.h.lab.PREFIX + "batch":
                entry = body["requests"][-1]
                require(
                    entry["path"] == lab.h.lab.PREFIX + "cart/apply-coupon"
                    and entry["body"] == {"code": "save10"},
                    "Batch drift",
                )
                entry["body"] = {"code": code}
            return send(verb, url, headers, body)

        begin = millis()
        with patch.object(client, "send", call):
            cart, status, bills = client.fresh(watch.country)
        end = e.d.parse(reads[0]["data"]["content"]["rendered"])
        (expires,) = [item.end for item in end.offers if item.code.lower() == code]
        total = delivered(watch.watch(code, expires), cart) if cart else None
        carts.append(
            {
                "code": code.upper(),
                "total": total,
                "start": begin,
                "finish": millis(),
                "http": status,
                "wire": sum(b["wire"] for b in bills),
            }
        )
        return watch.merchant, True, cart

    opts = {
        "digest": True,
        "marked": True,
        "clock": millis,
        "fetch": fetch,
        "permitted": lambda marked, *, digest: marked and digest and allowed,
    }
    with closing(sqlite3.connect(path)) as db:
        if first:
            agent.enroll(db, watch, source, **opts)
            state, candidate = "registered", None
        else:
            state, candidate = agent.wake(db, watch, source, read_cart=guest, **opts)
        [(has_code, last, stored)] = db.execute(
            "SELECT baseline IS NOT NULL,last,state FROM board"
        )
    return {
        "start": start,
        "finish": millis(),
        "count": client.count,
        "state": state,
        "candidate": candidate,
        "reads": reads,
        "carts": carts,
        "hasCode": has_code,
        "last": last,
        "stored": stored,
    }


def restart(path, watch, source, client, first=False, allowed=True):
    launch = millis()
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        result = pool.submit(
            worker, path, watch, source, client, first, allowed
        ).result(timeout=45)
    client.count = result["count"]
    return {"launch": launch, "exit": millis(), **result}


def screen(displays, job, code, end):
    screens, blank = displays
    k = "resume"
    panel = screens[k]
    require(panel.snapshot() == blank[k], "Stale screen")
    value = job["candidate"]
    lane = {"send": None, "ms": 0, "first": None, "different": False}
    if not value:
        return lane
    require(
        value == {"sku": lab.SKU, "coupon": code, "krw": lab.TARGET, "until": end},
        "Invalid handoff",
    )
    if millis() + 600 > end:
        return lane
    with patch.dict(
        run.native.PANEL, {"actual": run.badge(value["coupon"], value["krw"])}
    ):
        lane["send"] = millis()
        notice = panel.send("actual", min(3000, end - lane["send"]))
    trace = []
    while millis() < min(lane["send"] + 690, end):
        pixels = panel.snapshot()
        trace.append((millis(), pixels))
        time.sleep(0.006)
    panel.close(notice)
    time.sleep(0.09)
    require(panel.snapshot() == blank[k], "Uncleared screen")
    gold = run.calibrate(*displays, code)[k]
    lane["first"], lane["ms"] = run.longest(trace, gold, end)
    lane["different"] = any(v not in (gold, blank[k]) for _, v in trace)
    return lane


def trial(ask, client, ids, source, displays, background, kind):
    initial = e.fetch(client, source, "item")
    watch = e.base.watch_for(initial["data"], initial["start"], {"kind": kind})
    old = e.members(ids, kind, False)
    before = e.post(ask, client, lists=[old], denied=False) if old else None
    stage = e.post(ask, client, html=e.body(ids, background, before, 151))
    prior = {"prior": before["rows"][0]["code"]} if before else {}
    with TemporaryDirectory() as folder:
        db = Path(folder) / "one.sqlite"
        registration = restart(db, watch, source, client, first=True)
        targets = [e.members(ids, kind, True)]
        offer = e.post(
            ask, client, lists=targets, denied=kind in ("denied", "retry"), **prior
        )
        current = offer["rows"][0]
        publication = e.post(ask, client, html=e.body(ids, background, offer, 151))
        grants = {"start": watch.start, "until": watch.until, "zone": "KR"}
        code, end = current["code"], current["end"]
        truth = lab.quote(client, code, grants, end)
        jobs = []
        repair = None
        for j in range(2):
            if j and kind == "retry":
                repair = e.post(ask, client, lists=targets, prior=code, denied=False)
            job = restart(db, watch, source, client, allowed=kind != "revoked")
            job["screen"] = screen(displays, job, code, end * 1000)
            jobs.append(job)
    return {
        "kind": kind,
        "initial": initial,
        "previous": before,
        "stage": stage,
        "registration": registration,
        "current": offer,
        "publication": publication,
        "truth": truth,
        "jobs": jobs,
        "repair": repair,
    }


def measure():
    hashes = sources()
    lens = e.sizes()
    rows = []
    with (
        patch.object(e.shop, "router", e.router),
        e.shop.shop() as (ask, versions, client, setup),
        patch.object(run, "MODES", ("resume",)),
        run.desktops() as displays,
    ):
        ids = setup["ids"]
        source = e.shop.clear(ask, client)
        background = e.post(ask, client, lists=e.allocation(ids, lens), denied=False)
        for kind in CASES:
            result = trial(ask, client, ids, source, displays, background, kind)
            rows.append(result)
            print(
                kind,
                [(r["state"], r["screen"]["ms"]) for r in result["jobs"]],
                flush=True,
            )
        require(hashes == sources(), "Source drift")
        return {
            "writer": "process",
            "setup": setup,
            "versions": versions,
            "sources": hashes,
            "source": asdict(source),
            "background": background,
            "requests": client.count,
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

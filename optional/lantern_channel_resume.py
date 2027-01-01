"""Paired 1s and 2s wakes after closing the checkpoint, with staggered sales."""

import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_channel_watch as host

from . import lantern_channel_run as exp
from .lantern_channel_run import Subscription, lab, millis, require, run, s, sha

PLAN = "research/lantern-channel-resume-plan.ko.md"
MODES = ("early", "late")
RESET = """<?php
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null)!=='versions' || !isset($GLOBALS['input']['clearNotice'])) return;
add_action('wp_loaded', static function () {
    $p=wc_get_product($GLOBALS['input']['clearNotice']);
    if (get_current_user_id()!==0 || !$p || $p->get_sku()!=='BEAM-17') throw new RuntimeException('Wrong item');
    $p->set_short_description('');
    $p->save();
});
"""


def sources():
    return exp.sources() | {
        p: sha(p)
        for p in (
            PLAN,
            "optional/lantern_channel_resume.py",
            "tools/lantern_channel_watch.py",
        )
    }


original = s.router


def router(dest, source):
    result = original(dest, source)
    (dest / "wordpress/wp-content/mu-plugins/clear.php").write_text(RESET)
    return result


def wait(t):
    time.sleep(max(t - millis(), 0) / 1000)


def wake(db, watch, client):
    reads = []
    carts = []

    def fetch(path):
        page, log = exp.observe(client, path)
        reads.append(log)
        return page

    def quote(code):
        require(
            lab.notice.CODE.fullmatch(code.upper()) and code == code.lower(),
            "Fixture code",
        )
        send = client.send

        def bind(method, path, headers, body=None):
            if path == lab.h.lab.PREFIX + "batch":
                entry = body["requests"][-1]
                require(entry["body"] == {"code": "save10"}, "Unexpected cart code")
                entry["body"] = {"code": code}
            return send(method, path, headers, body)

        start = millis()
        with patch.object(client, "send", bind):
            cart, status, costs = client.fresh("KR")
        carts.append(
            {
                "code": code,
                "start": start,
                "finish": millis(),
                "http": status,
                "wire": sum(c["wire"] for c in costs),
            }
        )
        return cart

    with closing(sqlite3.connect(db)) as con:
        state, out = host.wake(
            con,
            watch,
            clock=millis,
            permitted=lambda: True,
            fetch=fetch,
            read_cart=quote,
        )
        cursor = con.execute("SELECT last FROM channel").fetchone()[0]
    return {
        "state": state,
        "ready": out,
        "cursor": cursor,
        "reads": reads,
        "carts": carts,
        "returned": millis(),
    }


def panel(out, desktop, blank):
    ready = out["ready"]
    out.update(send=None, first=None, ms=0, different=False)
    require(desktop.snapshot() == blank, "Panel still busy")
    if not ready or ready["until"] - millis() < 600:
        return []
    with patch.dict(
        run.native.PANEL, {"current": run.badge(ready["coupon"], ready["krw"])}
    ):
        out["send"] = millis()
        key = desktop.send("current", ready["until"] - out["send"])
    trace = []
    while millis() < min(out["send"] + 650, ready["until"]):
        pixels = desktop.snapshot()
        trace.append((millis(), pixels))
        time.sleep(0.007)
    desktop.close(key)
    return trace


def trial(ask, client, screens, blank, case, root):
    ask("versions", clearNotice=client.pid)
    registered = millis()
    items, reg = s.fetch(client, s.path([client.pid]))
    (item,) = items
    require(item["short_description"] == "" and item["sku"] == lab.SKU, "Reset")
    addr = lab.h.lab.address("KR")
    watch = Subscription(
        "local",
        client.pid,
        lab.SKU,
        "KR",
        addr["state"],
        addr["postcode"],
        lab.TARGET,
        registered,
        registered + 30000,
    )
    dbs = {k: root / (k + ".db") for k in MODES}
    for db in dbs.values():
        with closing(sqlite3.connect(db)) as con:
            host.enroll(con, watch, item["permalink"], reg["start"])
    later = int(case["id"][1:]) % 2 == 1
    lanes = {}
    traces = {}
    for k, t in zip(MODES, (1000, 2000), strict=True):
        if later == (k == "late"):
            if later:
                wait(reg["start"] + 1100)
            offer = s.publish(ask, client, case, life=3)
            truth = lab.quote(
                client,
                offer["code"],
                {"zone": "KR", "start": registered, "until": watch.until},
                offer["end"],
            )
            require(truth["total"] == lab.TARGET, "Wrong price")
        wait(reg["start"] + t)
        lanes[k] = wake(dbs[k], watch, client)
        traces[k] = panel(lanes[k], screens[k], blank[k])
    again = wake(dbs["early"], watch, client)
    time.sleep(0.090)
    require(
        all(p.snapshot() == blank[k] for k, p in screens.items()), "Panel not clear"
    )
    if any(traces.values()):
        gold = run.calibrate(screens, blank, offer["code"])
    for k, trace in traces.items():
        if trace:
            row = lanes[k]
            row["first"], row["ms"] = run.longest(trace, gold[k], offer["end"] * 1000)
            row["different"] = any(v not in (gold[k], blank[k]) for _, v in trace)
    return {
        "case": case["id"],
        "later": later,
        "registration": reg,
        "item": item,
        "seller": offer,
        "truth": truth,
        "lanes": lanes,
        "again": again,
    }


def measure(group):
    require(group in ("resume-a", "resume-b"), "Unknown trial")
    hashes = sources()
    rows = []
    with (
        patch.object(run, "MODES", MODES),
        patch.object(s, "router", router),
        s.shop() as (ask, versions, client, _),
        run.desktops() as displays,
    ):
        for case, kind in exp.events("short-" + group[-1])[::-1]:
            with TemporaryDirectory() as root:
                row = trial(ask, client, *displays, case, Path(root))
            print(
                group,
                row["case"],
                [v["ms"] for v in row["lanes"].values()],
                row["again"]["state"],
                flush=True,
            )
            rows.append(row)
        require(hashes == sources(), "Source drift")
        return {
            "group": group,
            "rows": rows,
            "versions": versions,
            "orders": ask("orders")["count"],
            "requests": client.count,
            "sources": hashes,
        }


if __name__ == "__main__":
    for group in sys.argv[1:]:
        exp.clock.keep(measure(group))

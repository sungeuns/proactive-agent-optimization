"""Scope-limited delivery experiment. Every endpoint lives inside bwrap."""

import secrets
import sqlite3
import sys
import tempfile
import threading
from contextlib import ExitStack, closing
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_backstop_live as site
from . import catch_renew_postmark_live as base
from .catch_renew_backstop_live import ARMS, HERE, SKU, lab, need, runtime, stamp


class Local(site.Receiver):
    def do_POST(self):
        server = self.server
        try:
            count = len(server.packets)
            status = self.observe()
            if count == len(server.packets):
                self.send_response_only(status)
                self.end_headers()
                return
            p = server.packets[-1]
            seq, tick, total, stock = p["record"]
            problem = server.problem if p["arm"] == "queue" else None
            saved = None
            if status == 204 and problem not in ("discard", "stale"):
                with closing(sqlite3.connect(server.db)) as db:
                    db.execute(
                        "insert into arrivals values(?,?,?,?,?)",
                        (p["arm"], seq, tick, total, stock),
                    )
                    db.commit()
                    saved = stamp()
            header = ""
            if saved is not None and problem != "lost_ack":
                header = f"{SKU}.{seq}"
            if problem == "stale":
                header = f"{SKU}.{seq - 1}"
            p.update(ack=header, saved=saved)
            self.send_response_only(status)
            if header:
                self.send_header("X-OW-Stored", header)
        except Exception:  # noqa: BLE001
            server.failed = True
            self.send_response_only(400)
        self.end_headers()


def setup():
    root = runtime.HERE
    src = (HERE / "catch_renew_backstop.php").read_text()
    block = (
        (HERE / "catch_renew_backstop_receipt.php").read_text().removeprefix("<?php")
    )
    tag = "if ($op==='expire') {"
    end = "$r['registration'][$arm]="
    need(src.count(tag) == 1 and src.count(end) == 1)
    src = src.replace(tag, block + "\n" + tag)
    src = src.replace(
        end,
        "$bs=get_option('bs_receivers',[]); $bs[$arm]=$hook->get_id(); update_option('bs_receivers',$bs);\n"
        + end,
    )
    (root / "postmark.php").write_text(src)
    (root / "receipt.php").write_bytes(
        Path("/lab/tools/offerwatch_renew_backstop_receipt.php").read_bytes()
    )


def study(root, mode, probe):
    setup()
    rep = mode == "repeat"
    with ExitStack() as stack:
        server = stack.enter_context(HTTPServer(("127.0.0.1", 8080), Local))
        server.keys = {arm: secrets.token_hex(32) for arm in ARMS}
        server.pings = []
        server.failed = False
        server.reject = ()
        server.lag = 0
        server.packets = []
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        stack.callback(th.join)
        stack.callback(server.shutdown)
        ctx = stack.enter_context(lab.service(root))
        ask, meta, _, _, _ = ctx
        ids = ask("shelf", op="rp_create")
        meta["catalog"] = ids

        meta["registration"] = ask("postmark", op="register", keys=server.keys)
        meta["pings"] = server.pings
        need(
            not server.failed
            and not server.packets
            and sorted(server.pings) == sorted(ARMS)
        )

        home = stack.enter_context(tempfile.TemporaryDirectory())
        server.db = Path(home) / "observations.sqlite"
        with closing(sqlite3.connect(server.db)) as db:
            db.execute(
                "create table arrivals(arm text,seq integer,tick integer,total integer,ok integer,primary key(arm,seq))"
            )
            db.commit()
        meta["batches"] = []
        pairs = [3, 9, 15, 21, 27] if "short" in sys.argv else list(range(1, 31))
        for pair in pairs[::-1] if rep else pairs:
            for total in (105000, 100000):
                problem = (
                    {
                        3: "reject",
                        9: "discard",
                        15: "stale",
                        21: "lost_ack",
                        27: "outage",
                    }.get(pair)
                    if total == 100000
                    else None
                )
                server.problem = problem
                server.reject = (
                    ARMS
                    if problem == "outage"
                    else ("queue",)
                    if problem == "reject"
                    else ()
                )
                server.packets = []
                sale = ask("postmark", op="save", total=total, sale=False)
                need(len(sale["pending"]) == 2)
                primary = ask("postmark", op="run", arms=["queue"])
                backup = ask("postmark", op="run", arms=list(ARMS[1:]))
                need(not server.failed and not backup["pending"])
                item = {
                    "pair": pair,
                    "sale": sale,
                    "primary": primary,
                    "backup": backup,
                    "packets": server.packets,
                }
                meta["batches"].append(item)
                if problem:
                    print(
                        problem,
                        primary["ack"],
                        primary.get("extra"),
                        [p["arm"] for p in server.packets],
                        file=sys.stderr,
                        flush=True,
                    )
        with closing(sqlite3.connect(server.db)) as db:
            meta["rows"] = db.execute(
                "select * from arrivals order by seq,arm"
            ).fetchall()
        if "short" in sys.argv:
            print(meta["batches"][1], file=sys.stderr)
    return meta


if __name__ == "__main__":
    with patch.object(base, "study", study):
        base.main(sys.argv[1])

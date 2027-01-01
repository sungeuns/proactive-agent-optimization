"""An original queued offer, subsequent manager edits and four live desktop policies."""

import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from unittest.mock import patch

from tools import lantern_latch as agent
from tools import lantern_latch_publish as merchant

from . import lantern_sprint_run as sprint
from .lantern_flash_run import (
    COUNT,
    ROOT,
    base,
    command,
    lab,
    need,
    now,
    prev,
    recorded,
    roster,
    route,
    seller,
    wp,
)
from .lantern_sprint_run import warm, worker

FOCUS = "63122"
SLOT = "s03b04"
CAP = 100000
ARMS = ("frozen", "cancel", "latest", "continuous")
PANELS = {
    str(value): ("LOC01  /  63122", f"비회원 예시  {value:,}원")
    for value in (98000, 99000, 100000, 100001)
}
CASES = (
    ("quiet", ()),
    ("other", ((4000, 7000),)),
    ("lower", ((3000, 4000),)),
    ("cap", ((5000, 4000),)),
    ("over", ((5001, 4000),)),
    ("return", ((5001, 4000), (4000, 4000))),
    ("new_sale", ((5001, 4000), (3000, 4000))),
    ("inside", ((5000, 4000), (4000, 4000))),
    ("withdraw", ((4000, 7000),)),
)


def schedule(i):
    return [
        lab.frame(single=s, base=b, prefix=9000 + i)
        for s, b in ((7000, 7000), (4000, 4000), *CASES[i][1])
    ]


def sources():
    return (
        sprint.run.sources()
        | sprint.sources()
        | {
            name: base.digest((ROOT / name).read_bytes())
            for name in (
                "research/lantern-latch-plan.ko.md",
                "research/lantern-latch-follow-plan.ko.md",
                "tools/lantern_latch.py",
                "tools/lantern_latch_publish.py",
                "optional/lantern_latch_run.py",
            )
        }
    )


def current(site, proc, path, packet, boundary):
    """Never export the internal token. Check the actual store, even without a new publication."""
    with closing(sqlite3.connect(path)) as db:
        token, raw = db.execute(
            "SELECT token,record FROM sprint WHERE one=1"
        ).fetchone()
    state, until, signal, sql = route.read(proc)
    return {
        "agrees": (
            raw == route.encode(packet)
            and state == packet["state"]
            and until == boundary
            and until * 1000 > now()
            and signal[1] == token
            and seller.latest(site.dir) == seller.head(packet)
        ),
        "sql": sql,
    }


def display(screens, i, amounts, limit, checked):
    need(all(s.state() == "blank" for s in screens))
    start = now()
    need(start + 715 < limit)
    arms = {}
    for j, s in enumerate(screens):
        label = ARMS[(i + j) % 4]
        value = amounts[label]
        sent = now()
        need(checked <= sent < checked + agent.WINDOW and sent + 690 < limit)
        if value is not None:
            s.send(str(value), timeout=625)
        arms[label] = {"screen": j, "sent": sent, "amount": value, "samples": []}
    while True:
        clock = now()
        for arm in arms.values():
            screen = screens[arm["screen"]]
            arm["samples"].append([now(), screen.state(), now()])
        if clock >= limit + 100:
            break
        time.sleep(0.015)
    need(all(s.state() == "blank" for s in screens))
    return {"start": start, "arms": arms}


def reference_pass(site):
    """Replay every state separately so monitoring all 96 members never delays delivery."""
    reader = route.Reader([*site.php, wp.PHAR], site.site, site.env, 10, "LOC01")
    events = []
    with ThreadPoolExecutor(4) as pool:
        for i in range(len(CASES)):
            for cfg in schedule(i):
                saved = recorded(lab.edit, site, cfg)
                read = recorded(reader.call)
                snapshot = {
                    k: read[1][k] for k in ("id", "sku", "unit", "series", "zones")
                }
                truth = list(
                    pool.map(lambda code: recorded(reader.call, code), lab.SAMPLES)
                )
                events.append({"edit": saved, "snapshot": snapshot, "truth": truth})
    return events


def exercise(site, proc, host, screens):
    reader = route.Reader([*site.php, wp.PHAR], site.site, site.env, 10, "LOC01")
    path = site.dir / "latch.sqlite"
    observations = []
    with route.tap.listen(site.dir) as sock, ThreadPoolExecutor(1) as pool:
        sock.settimeout(2)
        for i, (label, _) in enumerate(CASES):
            row = {"case": label, "edits": []}
            packets = []
            configs = schedule(i)
            for j, config in enumerate(configs):
                edit = recorded(lab.edit, site, config)
                need(sock.recv(16) == b"tap")
                # Retain a concurrent WP-CLI check on the display state itself.
                if j == len(configs) - 1:
                    oracle = pool.submit(recorded, reader.call, FOCUS)
                full = recorded(sprint.publish, proc, path, reader)
                packet, meta = full[1]
                packets.append(packet)
                notice = recorded(seller.ingest, site.dir, packet)
                if i == 0 and j == 0:
                    registration = seller.latest(site.dir) | {"watches": roster()}
                    row["init"] = recorded(host.call, "init", registration)
                if j == 1:
                    row["accept"] = recorded(host.call, "accept", notice[1])
                    need(row["accept"][1]["status"] == "stored")
                row["edits"].append(
                    {
                        "edit": edit,
                        "full": full,
                        "notice": notice,
                        "state_index": j,
                    }
                )
            if label == "withdraw":
                row["withdraw"] = recorded(host.call, "withdraw", {"slot": SLOT})
            msg, _, zones = merchant.prepare(packets, now())
            samples = list(zones.values())
            carts = row["checks"] = recorded(proc.carts, samples, standalone=True)
            check_args = (site, proc, path, packet, meta["until"])
            row["before"] = recorded(current, *check_args)
            need(row["before"][1]["agrees"])
            at = now()
            proof = merchant.authorize(packets, carts[1], at)
            row["issued"] = [at, proof, now()]
            data = {"take_once": True, "head": seller.latest(site.dir), "proof": proof}
            row["host"] = recorded(host.call, "pending", data)
            row["second"] = recorded(host.call, "pending", data)
            need(not row["second"][1]["ready"])
            row["final"] = recorded(current, *check_args)
            need(row["final"][1]["agrees"])
            hot = {r["slot"]: r["sample_krw"] for r in row["host"][1]["ready"]}
            origin = next(r[3] for r in msg["drops"] if r[0] <= FOCUS <= r[1])
            latest = next(r[3] for r in proof["prices"] if r[0] <= FOCUS <= r[1])
            agreed = label != "withdraw"
            amounts = {
                "frozen": origin if agreed else None,
                "cancel": origin if agreed and proof["seq"] == msg["seq"] else None,
                "latest": latest if agreed and latest <= CAP else None,
                "continuous": hot.get(SLOT),
            }
            row["display"] = display(
                screens, i, amounts, proof["expires"], proof["checked"]
            )
            row["live_cart"] = oracle.result(timeout=5)
            observations.append(row)
            print(
                label,
                list(amounts.values()),
                proof["expires"] - row["display"]["start"],
                flush=True,
            )
        # The head is still the last published record when a new save is only a hint.
        earlier = recorded(lab.edit, site, lab.frame(single=3000))
        need(sock.recv(16) == b"tap")
        public = recorded(sprint.publish, proc, path, reader)
        packet, meta = public[1]
        notice = recorded(seller.ingest, site.dir, packet)
        check_args = (site, proc, path, packet, meta["until"])
        dirty = recorded(lab.edit, site, lab.frame(single=7000))
        need(sock.recv(16) == b"tap")
        check = recorded(current, *check_args)
        need(not check[1]["agrees"])
        need(check[2] < packet["expires"])
        conflict = {
            "initial": earlier,
            "public": public,
            "notice": notice,
            "edit": dirty,
            "head": seller.latest(site.dir),
            "current": check,
            "truth": recorded(reader.call, FOCUS),
        }
    return {"rows": observations, "unpublished": conflict}


def measure():
    sig = sources()
    # Same isolated OpenClaw runtime and allowed ops. Only the Python inbox changes.
    with (
        patch.object(warm, "STREAM", ROOT / "tools/lantern_latch.py"),
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
    ):
        screens = [stack.enter_context(base.display.desktop()) for _ in ARMS]
        for screen in screens:
            prev.calibrate(screen)
        with lab.isolated() as site, worker(site) as proc, warm.host() as host:
            data = {
                "sources": sig,
                "store": site.initial,
                "activation": site.activation,
                "templates": [screen.templates for screen in screens],
                "runtime": host.versions(),
                "before": command(site, COUNT),
            }
            data.update(exercise(site, proc, host, screens))
            data["after"] = command(site, COUNT)
            need(data["before"] == data["after"] and sig == sources())
    with lab.isolated() as ref:
        need(ref.initial == data["store"] and command(ref, COUNT) == data["before"])
        data["reference"] = reference_pass(ref)
        data["reference_after"] = command(ref, COUNT)
        need(data["before"] == data["reference_after"] and sig == sources())
    return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())

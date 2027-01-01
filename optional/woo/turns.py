"""Paired, repeated sales. Persist each approved watch and its last attempt separately."""

import argparse
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import now, publish
from pao.core import Agent, require
from pao.demo import offer
from tools.basket_choice import verify_quote
from tools.zone_offer import render

from . import pool_trial as source
from .basket import TimedSession
from .receipt_trial import wait
from .screen import inspect
from .skill_trial import compact
from .zones import COUNTRIES, guest

RESULT = source.ROOT / "results/turns-woo.json"
PENDING = source.ROOT / "artifacts/turns-progress.json"
SERIES = ("JJJKKK", "KKKJJJ", "JKJKJK", "JJJJJJ")
METHODS = ("html", "markup", "rotate", "split", "text", "block", "audit", "revision")
SLOTS = tuple("abcdefgh")
CAP = 4


def prepare(path):
    agent = Agent(path, source.clock)
    expires = source.clock() + 3600
    initial = offer(1, total=140000, sku="UTC", until=expires)
    with agent.transaction() as db:
        db.executescript("""
        CREATE TABLE turns (pos INTEGER PRIMARY KEY, zone TEXT, sid TEXT UNIQUE,
            last INTEGER DEFAULT 0);
        CREATE TABLE budget (turn INTEGER PRIMARY KEY);
        """)
    for pos in range(1, 27):
        sid = agent.propose(
            initial,
            "private",
            approved=True,
            ceiling=100000,
            kind="price",
            expires=expires,
        )
        agent.decide(sid, initial, 1, "init", activate=True)
        with agent.transaction() as db:
            db.execute(
                "INSERT INTO turns(pos,zone,sid) VALUES (?,?,?)",
                (pos, "KR" if pos <= 13 else "JP", sid),
            )
        if pos in (1, 14):
            agent.revoke(sid)


def cancel(agent, pos):
    with agent.transaction() as db:
        sid = db.execute("SELECT sid FROM turns WHERE pos=?", (pos,)).fetchone()[0]
    agent.revoke(sid)


def pick(rows, method, allowed, count):
    require(method in METHODS and 0 <= count <= CAP)
    valid = [row for row in rows if row[1] in allowed]
    if method in ("rotate", "split"):
        valid.sort(key=lambda x: (x[2], x[0]))
    else:
        valid.sort(key=lambda x: x[0])
    if method == "split":
        groups = [[row for row in valid if row[1] == zone] for zone in COUNTRIES]
        valid = [g[i] for i in range(count) for g in groups if i < len(g)]
    return valid[:count]


def reserve(agent, method, allowed, turn, count):
    # Replaying the same turn cannot consume extra private checks. A crash after
    # reservation can waste a slot. This lab never retries an unobserved result.
    with agent.transaction() as db:
        if not db.execute("INSERT OR IGNORE INTO budget VALUES(?)", (turn,)).rowcount:
            return []
        rows = [
            tuple(row)
            for row in db.execute(
                """
            SELECT t.pos,t.zone,t.last,t.sid FROM turns t JOIN watches w ON t.sid=w.id
            WHERE w.state='active' AND w.expires>? AND w.sku='UTC'
            AND w.kind='price' AND w.currency='KRW' AND t.last<?""",
                (agent.clock(), turn),
            )
        ]
        selected = pick(rows, method, allowed, count)
        db.executemany(
            "UPDATE turns SET last=? WHERE pos=?", [(turn, r[0]) for r in selected]
        )
        return selected


def status(agent):
    renewed = Agent(agent.path, agent.clock)
    with renewed.transaction() as db:
        return [
            list(r)
            for r in db.execute("""
            SELECT pos,state,last,version FROM turns JOIN watches ON sid=watches.id ORDER BY pos""")
        ]


def order(i, t):
    start = (i + t - 1) % len(METHODS)
    return METHODS[start:] + METHODS[:start]


def delivery(seq, t, new, previous):
    # A controlled loss of a new public document or both document and signal.
    lag = (seq == "JKJKJK" and t in (2, 5)) or (seq == "JJJJJJ" and t == 1)
    chosen = previous if lag else new
    signal = previous[0] if seq == "JKJKJK" and t == 5 else new[0]
    return chosen, signal


def campaign(ask, pid, paths, views, teams, controls, seq, t, pair, packet, signal):
    agents = {name: Agent(paths[name], source.clock) for name in pair}
    if seq == "JJJJJJ" and t == 3:
        for a in agents.values():
            cancel(a, 26)
    start = now() // 1000 + 2
    base = start * 1000
    scheduled = ask(
        "discovery", op="schedule", first=start, end=start + 2, price=100000
    )
    require(scheduled == {"alarm": start, "end": start + 2})
    views.start(start, SLOTS, coverage_ms=2000)
    wait(base, 25)

    def offset():
        return now() - base

    def read(zone, agent=None, job=None, slot=None):
        began = offset()
        pos = None
        if job:
            pos, dest, _, sid = job
            state = agent.watch(sid)
            require(
                dest == zone
                and state["state"] == "active"
                and state["expires"] > source.clock()
            )
        cart = guest(ask, pid, zone)
        _, total = verify_quote(cart, "UTC", 100000, 10000, "required")
        received = offset()
        state = "sample"
        if job:
            current = offer(t + 1, sku="UTC", total=total, until=start + 2)
            state = agent.decide(sid, current, t + 1, "sale" + str(t))
        commit = offset()
        if state == "recorded" and commit <= 1500:
            require(total == 90000)
            views.sent[SLOTS[slot]] = offset()
            views.screens[slot].send("woo_exact", timeout=300)
        return [zone, pos, began, received, commit, state, cart]

    def lane(index, name, raw, doc):
        pool = teams[index]
        agent = agents[name]
        tag, conditions = packet
        advertised = doc | {"zones": conditions}
        method = (
            name
            if name in ("markup", "text", "block", "audit")
            else ("text" if name == "revision" else "html")
        )
        body = source.document(method, raw, advertised)
        zones = source.screen(method, body)
        refreshed = None
        if name == "revision" and tag != signal:
            live = ask("zones", op="read", id=pid)
            refreshed = render(live, typed=False)
            zones = source.screen("text", refreshed)
        sample = None
        if name == "audit":
            require(len(zones) == 1)
            sample = read(zones[0])
            zones = source.prioritize(zones, {sample[0]: sample[-1]["total"]})
        jobs = reserve(agent, name, zones, t, CAP - int(sample is not None))
        ready = offset()
        tasks = [
            pool.submit(read, job[1], agent, job, CAP * index + j)
            for j, job in enumerate(jobs)
        ]
        checks = [job.result() for job in tasks]
        return {
            "document": body,
            "refreshed": refreshed,
            "sample": sample,
            "ready": ready,
            "checks": checks,
            "end": offset(),
        }

    begin = offset()
    product = controls.submit(ask, "discovery", op="snapshot")
    public = ask("zones", op="read", id=pid)
    raw = product.result()
    delivered = offset()
    with ThreadPoolExecutor(2) as join:
        trials = {
            name: join.submit(lane, index, name, raw, public)
            for index, name in enumerate(pair)
        }
        truth = {z: controls.submit(read, z) for z in COUNTRIES}
        records = {k: v.result() for k, v in trials.items()}
        refs = {k: v.result() for k, v in truth.items()}
    done = offset()
    wait(base, 2050)
    after = guest(ask, pid, "KR")
    require(after["total"] == 140000)
    ask("discovery", op="cancel")
    screens = views.finish(start=0, end=2000, eligible=False)
    for ix, (key, row) in enumerate(records.items()):
        a = agents[key]
        row["state"] = status(a)
        with a.transaction() as db:
            ids = {sid: pos for sid, pos in db.execute("SELECT sid,pos FROM turns")}
        row["inbox"] = sorted(
            [ids[r["sub"]], r["version"], r["total"]]
            for r in Agent(a.path, a.clock).receipts()
        )
        for j in range(CAP):
            s = screens[SLOTS[CAP * ix + j]]
            valid = (
                j < len(row["checks"])
                and refs[row["checks"][j][0]][-1]["total"] <= 100000
            )
            s["score"] = inspect(s["samples"], start=0, end=2000, eligible=valid)
    return {
        "series": seq,
        "turn": t,
        "pair": pair,
        "start": start,
        "observed": public,
        "packet": packet,
        "signal": signal,
        "after": after,
        "begin": begin,
        "delivered": delivered,
        "done": done,
        "control": refs,
        "lanes": records,
        "screens": screens,
        "unknown": views.errors,
    }


def measure():
    from .runtime import store

    with (
        TemporaryDirectory() as tmp,
        ExitStack() as stack,
        store(bytecode=True) as ask,
        ThreadPoolExecutor(2) as first,
        ThreadPoolExecutor(2) as second,
        ThreadPoolExecutor(2) as controls,
    ):
        src = Path(tmp) / "enrolled.db"
        prepare(src)
        pid = ask("seed", items=[{"sku": "UTC", "price": 150000}], before_coupon=False)[
            "ids"
        ]["UTC"]
        ask("zones", op="setup")
        views = TimedSession(stack)
        data = {
            "versions": ask("versions"),
            "initial": {z: guest(ask, pid, z) for z in COUNTRIES},
            "events": [],
        }
        paths = {m: Path(tmp) / (m + ".db") for m in METHODS}
        for i, seq in enumerate(SERIES):
            for path in paths.values():
                shutil.copyfile(src, path)
            last = (0, None)
            for t, symbol in enumerate("K" + seq):
                for z, b in source.rules(symbol).items():
                    ask("zones", op="set", country=z, before_coupon=b)
                observed = ask("zones", op="read", id=pid)["zones"]
                current = (last[0] + int(observed != last[1]), observed)
                if t:
                    packet, signal = delivery(seq, t, current, last)
                    methods = order(i, t)
                    for j in range(0, len(methods), 2):
                        pair = methods[j : j + 2]
                        event = campaign(
                            ask,
                            pid,
                            paths,
                            views,
                            (first, second),
                            controls,
                            seq,
                            t,
                            pair,
                            packet,
                            signal,
                        )
                        data["events"].append(event)
                        publish(PENDING, compact(data))
                        views.screens.append(views.screens.pop(0))
                        print(
                            seq,
                            t,
                            pair,
                            event["done"],
                            len(event["unknown"]),
                            sum(
                                s["score"]["confirmed"]
                                for s in event["screens"].values()
                            ),
                            flush=True,
                        )
                last = current
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0)
        return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true", required=True)
    p.parse_args()
    require(not RESULT.exists() and not PENDING.exists())
    report = measure()
    with RESULT.open("xb") as f:
        f.write(compact(report) + b"\n")

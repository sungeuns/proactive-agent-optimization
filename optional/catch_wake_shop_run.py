"""Opt-in WooCommerce lab. Public drop messages are local, simulated deliveries."""

import sys
from pathlib import Path
from unittest.mock import patch

from . import catch_follow_shop_run as lab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

trial, fixture, client = lab.trial, lab.sources, lab.client
base, shop, old, rec = trial.base, trial.shop, trial.old, trial.rec
SKU = trial.SKU
FILE = ROOT / "results/measured/catch-wake-shop.json"
PLAN = ROOT / "research/catch-wake-shop-plan.ko.md"
PLAN_SHA = "6ac4e3f44d01bc9b516ea50d7c8039035c508422e0e86a155ef17b26744ca4e3"
ARMS = (
    "html_fixed",
    "table_fixed",
    "follow_fixed",
    "html_wake",
    "table_wake",
    "follow_wake",
    "follow_cross",
)
CASES = (
    ("direct", (120000, 120000, 99000)),
    ("hidden", (99000, 120000, 99000)),
    ("hidden_edge", (100000, 101000, 100000)),
    ("hidden_cheaper", (99000, 110000, 98000)),
    ("lasting", (120000, 99000, 99000)),
    ("short", (120000, 99000, 120000)),
    ("rebound", (120000, 98000, 99000)),
    ("edge_short", (101000, 100000, 101000)),
    ("stair", (120000, 110000, 99000)),
    ("duplicate", (120000, 99000, 120000)),
    ("drop", (120000, 99000, 120000)),
    ("delay", (120000, 99000, 120000)),
    ("slow_body", (120000, 99000, 120000)),
    ("lost", (120000, 120000, 99000)),
    ("flat", (99000, 99000, 99000)),
    ("equal", (99000, 100000, 99000)),
    ("still_over", (120000, 110000, 120000)),
    ("gap_hidden", (99000, 120000, 99000)),
    ("shipping", (120000, 120000, 99000)),
    ("withdrawn", (120000, 120000, 99000)),
    ("late", (120000, 120000, 99000)),
)


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "runner": digest(Path(__file__).read_bytes()),
        "fixture": digest(canonical(fixture())),
    }


def publish(folder, name, tables):
    bodies = lab.publisher(name, tables)
    for mode in ("html", "table", "follow"):
        (folder / (mode + ".body")).write_bytes(bodies[mode].encode())
    return bodies


def signals(name, tables, state):
    incoming = {"wake": [], "cross": []}
    tick = len(tables) - 1
    if not tick or name == "gap_hidden":
        return incoming
    if tick == 2 and "late" in state:
        incoming = state.pop("late")
    before = tables[-2][1][SKU]
    at, current = tables[-1]
    after = current[SKU]
    if after >= before:
        return incoming
    for key, body in (
        ("wake", [lab.SERIES, at]),
        ("cross", [lab.SERIES, at, SKU, before, after]),
    ):
        incoming[key].extend(
            [client.encode(body).decode()] * (2 if name == "duplicate" else 1)
        )
    if name in ("delay", "drop"):
        if name == "delay":
            state["late"] = incoming
        return {"wake": [], "cross": []}
    return incoming


def choose(key, incoming, user, tick, at, spent):
    if not tick:
        return "open"
    if key in spent:
        return None
    policy = key.split("_")[1]
    if policy == "fixed":
        return "fixed" if tick == 2 else None
    for msg in incoming[policy]:
        series, stamp, *data = client.decode(msg.encode())
        if series != user["series"] or stamp != at:
            continue
        if policy == "wake":
            return "wake"
        sku, before, after = data
        if sku == user["sku"] and before > user["cap"] >= after:
            return "cross"
    return "fallback" if tick == 2 else None


WORKER = """
import os,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from tools import offerwatch_catch_follow as f
from tools import offerwatch_catch_inbox as inbox
from tools import offerwatch_catch_preview as preview
at,jobs=f.decode(sys.stdin.buffer.read())
received=[]
for key,user,delay in jobs:
    mode=key.split("_")[0]
    data=Path(mode+".body").read_bytes()
    received.append((key,mode,user,data))
if delay:
    start=time.time_ns()//1000000
    time.sleep(delay/1000)
    Path("pause").write_bytes(f.encode([start,time.time_ns()//1000000]))
for key,mode,user,body in received:
    path=Path(key)/(mode+".db")
    if mode=="follow":
        result=f.handle(path,["sync",at,at,body.decode()],user)
    else:
        if mode=="table":
            body=preview.read_table("Coast",body,at)
        result=inbox.handle(path,"init" if user else "sync",at,at,body,user)
    f.need(result==f.view("stored"))
os._exit(71)
"""


def visit(folder, name, order, tables, users, state):
    tick = len(tables) - 1
    at = tables[-1][0]
    if not tick:
        state.clear()
        state["spent"] = set()
        for key in order:
            (folder / key).mkdir(mode=0o700)
            if key.startswith("follow_"):
                del users[key]["mode"], users[key]["wait"]
            elif key.startswith("table_"):
                users[key]["mode"] = "run"
    public = rec(publish, folder, name, tables)
    signal = rec(signals, name, tables, state)
    picks = {}
    for key in order:
        reason = choose(key, signal[1], users[key], tick, at, state["spent"])
        if reason:
            picks[key] = reason
    if tick:
        state["spent"].update(picks)
    delay = 1100 if tick == 1 and name == "slow_body" else 0
    jobs = [
        [key, users[key] if not tick else None, delay]
        for key in picks
        if name != "lost" or tick != 2
    ]
    with patch.object(lab, "WORKER", WORKER):
        crash = rec(lab.start, folder, at, jobs) if jobs else None
    pause = client.decode((folder / "pause").read_bytes()) if delay else None
    readers = {}
    for key, _, _ in jobs:
        mode = key.split("_")[0]
        readers[key] = rec(lab.recover, folder / key, mode, at, public[1][mode])
    return {
        "public": public,
        "signal": signal,
        "picks": picks,
        "crash": crash,
        "pause": pause,
        "readers": readers,
    }


def decide(view, edit, fault, site, workers, devices, fee):
    if fault == "late":
        old.until(edit["at"] + 1500)
    consent = fault != "withdrawn"
    tickets = {k: r[1]["ticket"] for k, r in view["readers"].items() if r[1]["ticket"]}
    firm = min(edit["at"] + 5000, edit["until"])
    carts = view["carts"] = {}
    with patch.object(base, "PHP", fee if fault == "shipping" else base.PHP):
        if fault == "shipping":
            view["change"] = rec(
                base.call, site, "edit", "new", *shop.LOW, *base.NORMAL
            )
        auth = old.now()
        if consent and tickets and auth < firm:
            carts[SKU] = rec(base.call, site, "quote", SKU)
    quote = carts[SKU][1] if carts else None
    view.update(firm=firm, consent=consent, authorized_at=auth)
    decisions = view["decisions"] = {}
    now = old.now()
    for arm in devices:
        status = shop.gate.check(
            tickets.get(arm),
            quote,
            sku=SKU,
            cap=trial.CAP,
            observed=edit["at"] // 1000,
            sale=edit["until"],
            firm=firm,
            now=now,
            consent=consent,
        )
        decisions[arm] = {"status": status, "at": now}
    for arm, (_, screen, _) in devices.items():
        if decisions[arm]["status"] == "ready":
            key = old.panel(((SKU, tickets[arm]["total"]),))
            need(key in old.PANELS and old.now() + 3630 < firm)
            decisions[arm].update(key=key, send=rec(screen.send, key, timeout=3500))
    old.until(max(firm + 10, old.now() + 850))


def measure():
    with (
        patch.object(trial, "decide", decide),
        patch.multiple(lab, ARMS=ARMS, CASES=CASES, sources=sources, visit=visit),
    ):
        return lab.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    initial = sources()
    doc = measure()
    need(doc["sources"] == initial == sources())
    raw = canonical(doc)
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))

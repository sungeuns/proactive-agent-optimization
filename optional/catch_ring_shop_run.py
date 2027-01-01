"""Opt in to one fully isolated store. Compare the time of one fresh journal read."""

import sys
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_follow as follow
from tools import offerwatch_catch_pages as pages

from . import catch_follow_shop_run as lab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

trial = lab.trial
FILE = ROOT / "results/measured/catch-ring-shop.json"
PLAN = ROOT / "research/catch-ring-shop-plan.ko.md"
PLAN_SHA = "adc0a6cc29e2f97d972bc142e75c7addec0ddf544c0337059392dbd9d86d0455"
ARMS = ("first", "last", "change", "down", "cross", "every")
EVENTS = ("change", "down", "cross")
CASES = (
    *lab.CASES,
    ("stair", (125000, 110000, 99000)),
    ("rise", (110000, 120000, 99000)),
    ("waiting", (120000, 120000, 99000)),
    ("peer", (120000, 120000, 99000)),
    ("duplicate", (120000, 99000, 99000)),
    ("drop", (120000, 99000, 120000)),
    ("delay", (120000, 99000, 120000)),
)
fixture, case, php = lab.sources, trial.run_case, trial.shop.php


def allow_stair(shipping=False):
    raw = php(shipping)
    for old, new in (
        (b"'120000', '96000'", b"'120000', '96000', '125000'"),
        (b"'110000','120000'", b"'110000','120000','125000'"),
        (b"'100000','124000'", b"'100000','124000','129000'"),
    ):
        need(raw.count(old) == 1)
        raw = raw.replace(old, new)
    return raw


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "fixture": digest(canonical(fixture())),
        "runner": digest(Path(__file__).read_bytes()),
        "main": digest(allow_stair()),
        "fee": digest(allow_stair(True)),
    }


def run_case(root, site, workers, screens, index, name, amounts):
    regular = (129000, 124000) if name == "stair" else trial.base.NORMAL
    with (
        patch.object(trial.base, "NORMAL", regular),
        patch.object(trial.shop, "php", allow_stair),
    ):
        return case(root, site, workers, screens, index, name, amounts)


def publish(folder, name, tables):
    observed = [[at, board.copy()] for at, board in tables]
    if name == "waiting":
        del observed[0][1][trial.SKU]
    if len(observed) > 1:
        if name.startswith("gap_"):
            del observed[1][1][trial.SKU]
        if name == "peer":
            del observed[1][1]["SKU0001"]
    line = pages.publish(lab.SERIES, observed[-2:]).decode()
    path = folder / "journal.ndjson"
    with path.open("xb" if len(tables) == 1 else "ab") as stream:
        stream.write(line.encode() + b"\n")
    return line


def arrivals(tick, name, line, state):
    if not tick:
        return []
    if tick == 1:
        if name == "delay":
            state["delayed"] = line
        if name in ("drop", "delay"):
            return []
        if name == "duplicate":
            return [line, line]
    if "delayed" in state:
        return [state.pop("delayed"), line]
    return [line]


def advance(user, state, at, line):
    """Consume one public page. Ignore stale, repeated and disconnected intervals."""
    if lab.client.decode(line.encode())[3] != at:
        return None
    base, edits = pages.parse(line.encode(), user["series"], at)
    if base != state["at"]:
        return None
    before = state["price"]
    after = before
    for _, rows in edits:
        for key, value in rows:
            if key == user["sku"]:
                after = value
    state.update(price=after, at=at)
    if before is None or after is None:
        return None
    return {
        "change": before != after,
        "down": before > after,
        "cross": before > user["cap"] >= after,
    }


def select(order, tick, at, signals, users, state):
    chosen = {}
    for arm in order:
        if arm not in EVENTS:
            if arm in ("every", "first" if tick == 1 else "last"):
                chosen[arm] = "fixed"
            continue
        watch = state[arm]
        for signal in signals:
            facts = advance(users[arm], watch, at, signal)
            if facts and facts[arm] and not watch["spent"]:
                chosen[arm] = "event"
                watch["spent"] = True
        if tick == 2 and not watch["spent"]:
            chosen[arm] = "fallback"
            watch["spent"] = True
    return chosen


# Separate process. Each watch opens and reads the current file just once.
# The parent can replay the same bytes after the exit without a second fetch.
WORKER = """
import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from tools import offerwatch_catch_follow as f
at,jobs=f.decode(sys.stdin.buffer.read())
for key,user in jobs:
    body=Path("journal.ndjson").read_bytes().decode("ascii")
    answer=f.handle(Path(key+".db"),["sync",at,at,body],user)
    f.need(answer==f.view("stored"))
os._exit(71)
"""


def recover(folder, key, at, body):
    path = folder / (key + ".db")
    replay = follow.handle(path, ["sync", at, at, body])
    ticket = follow.handle(path, ["take", at, at])
    again = follow.handle(path, ["take", at, at])
    need(replay == follow.view("replay") and again == follow.view("empty"))
    need(ticket["status"] in ("review", "empty"))
    return {
        "replay": replay,
        "again": again,
        "ticket": ticket if ticket["status"] == "review" else None,
    }


def visit(folder, name, order, tables, users, state):
    at = tables[-1][0]
    tick = len(tables) - 1
    public = trial.rec(publish, folder, name, tables)
    line = public[1]
    signals = arrivals(tick, name, line, state)
    if not tick:
        state.clear()
        state["body"] = ""
        for key in order:
            del users[key]["mode"], users[key]["wait"]
        chosen = {key: "open" for key in order}
    else:
        chosen = select(order, tick, at, signals, users, state["watches"])
    state["body"] += line + "\n"
    lost = tick == 2 and name == "lost"
    jobs = [[key, users[key] if not tick else None] for key in chosen if not lost]
    with patch.object(lab, "WORKER", WORKER):
        crash = trial.rec(lab.start, folder, at, jobs) if jobs else None
    readers = {
        key: trial.rec(recover, folder, key, at, state["body"]) for key, _ in jobs
    }
    if not tick:
        state["watches"] = {}
        for key in EVENTS:
            watch = state["watches"][key] = {"at": 0, "price": None, "spent": False}
            advance(users[key], watch, at, line)
    return {
        "public": public,
        "signals": signals,
        "chosen": chosen,
        "crash": crash,
        "readers": readers,
    }


def measure():
    with (
        patch.object(trial, "run_case", run_case),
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

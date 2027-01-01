"""Guest WooCommerce experiment with eight private displays and receiver restarts."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_overlap_run as client
from tools import offerwatch_catch_inbox as inbox

from . import catch_shop_run as trial
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, shop, rec = trial.base, trial.old, trial.shop, trial.rec
SKU, CAP, SERIES = trial.SKU, trial.CAP, trial.SERIES
FILE = ROOT / "results/measured/catch-handoff.json"
PLAN = ROOT / "research/catch-handoff-plan.ko.md"
PLAN_SHA = "57600f1df63ed13a16f1ef39883fc089173e903df81bad87f51a5967e3cf9daa"
ARMS = (
    "html_a",
    "json_a",
    "run_a",
    "html_ab",
    "json_ab",
    "run_ab",
    "legacy_html_ab",
    "legacy_run_ab",
)
CASES = (
    ("direct", (120000, 120000, 99000)),
    ("short", (120000, 99000, 120000)),
    ("short_a", (120000, 99000, 120000)),
    ("short_both", (120000, 99000, 120000)),
    ("hidden_a", (99000, 120000, 99000)),
    ("hidden_both", (99000, 120000, 99000)),
    ("rebound_a", (120000, 98000, 99000)),
    ("rebound_both", (120000, 98000, 99000)),
    ("end_a", (120000, 120000, 99000)),
    ("crash", (120000, 120000, 99000)),
    ("crash_hidden", (99000, 120000, 99000)),
    ("equal", (99000, 100000, 99000)),
    ("shipping", (120000, 120000, 99000)),
    ("withdrawn", (120000, 120000, 99000)),
    ("late", (120000, 120000, 99000)),
)


fixture = trial.sources


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "fixture": digest(canonical(fixture())),
        "runner": digest(Path(__file__).read_bytes()),
        "inbox": digest(Path(inbox.__file__).read_bytes()),
        "client": digest(Path(client.__file__).read_bytes()),
    }


# The receiver cannot see the other path or the later checkout. A crash loses
# the whole reply, including the direct (legacy) review returned by sync.
WORKER = """
import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from tools import lantern_latch_pulse_gap_window_overlap_run as client
from tools import offerwatch_catch_inbox as inbox
at, jobs, crash = client.decode(sys.stdin.buffer.read())
out={}
for key,body,user in jobs:
    fn=client.handle if key.startswith('legacy_') else inbox.handle
    out[key]=fn(Path(key+'.db'),'init' if user else 'sync',at,at,body.encode(),user)
if crash:
    os._exit(71)
sys.stdout.buffer.write(client.encode(out))
"""


def mode(arm):
    return arm.split("_")[-2]


def deliver(folder, channel, case, tick, order, at, public, users):
    lost = (tick == 1 and (case.endswith("_both") or case == "crash_hidden")) or (
        channel == "a"
        and (
            (tick == 1 and case in ("short_a", "hidden_a", "rebound_a"))
            or (tick == 2 and case == "end_a")
        )
    )
    if lost:
        return {"path": channel, "status": "lost", "responses": {}}
    crash = channel == "a" and tick == 2 and case in ("crash", "crash_hidden")
    jobs = [[key, public[mode(key)], users[key] if not tick else None] for key in order]
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-S", "-c", WORKER, str(ROOT)],
        cwd=folder,
        input=client.encode([at, jobs, crash]),
        capture_output=True,
        timeout=6,
        check=False,
    )
    if proc.returncode not in (0, 71):
        raise RuntimeError(proc.stderr.decode("utf8", "replace")[-1000:])
    need(not proc.stderr and proc.returncode == (71 if crash else 0))
    if crash:
        need(not proc.stdout)
        return {"path": channel, "status": "crash", "responses": {}}
    replies = client.decode(proc.stdout)
    need(set(replies) == set(order))
    return {"path": channel, "status": "ok", "responses": replies}


def take(folder, key, tick, at, paths):
    ticket = again = None
    if key.startswith("legacy_"):
        result = paths[-1][1]["responses"].get(key)
        if result and result["status"] == "review":
            ticket = result
    elif tick and any(
        item[1]["status"] != "lost" and (item[1]["path"] == "a" or key.endswith("_ab"))
        for item in paths
    ):
        path = folder / (key + ".db")
        result = inbox.handle(path, "take", at, at)
        need(result["status"] in ("review", "empty"))
        if result["status"] == "review":
            ticket = result
        again = inbox.handle(path, "take", at, at)
        need(again == client.view("empty"))
    return {"ticket": ticket, "again": again}


def visit(folder, name, order, tables, users, _cursors):
    tick = len(tables) - 1
    at = tables[-1][0]
    if not tick:
        for arm in order:
            users[arm]["mode"] = mode(arm)
    public = rec(trial.trial.publish, tables)
    paths = []
    for channel in ("a", "b"):
        targets = [k for k in order if channel == "a" or k.endswith("_ab")]
        frame = rec(deliver, folder, channel, name, tick, targets, at, public[1], users)
        paths.append(frame)
        if frame[1]["status"] == "ok":
            break
    readers = {k: rec(take, folder, k, tick, at, paths) for k in order}
    return {"public": public, "paths": paths, "readers": readers}


def measure():
    with patch.multiple(trial, ARMS=ARMS, CASES=CASES, sources=sources, visit=visit):
        return trial.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    buf = canonical(measure())
    with FILE.open("xb") as f:
        f.write(buf)
    print(len(buf), digest(buf))

"""Opt in to a private WooCommerce instance and six virtual desktops."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_overlap_run as client
from tools import offerwatch_catch_follow as follow
from tools import offerwatch_catch_inbox as inbox
from tools import offerwatch_catch_pages as pages
from tools import offerwatch_catch_preview as preview

from . import catch_shop_run as trial
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-follow-shop.json"
PLAN = ROOT / "research/catch-follow-shop-plan.ko.md"
PLAN_SHA = "32c730492ea7d5a38e5ed02f7c53a987c0ac89b1f8c1c28a5f8dc770aba2c635"
ARMS = ("html", "json", "table", "run", "follow", "poll")
CASES = (
    ("direct", (120000, 120000, 99000)),
    ("hidden", (99000, 120000, 99000)),
    ("lasting", (120000, 99000, 99000)),
    ("short", (120000, 99000, 120000)),
    ("rebound", (120000, 98000, 99000)),
    ("equal", (99000, 100000, 99000)),
    ("gap_hidden", (99000, 120000, 99000)),
    ("gap_lasting", (120000, 99000, 99000)),
    ("gap_direct", (120000, 120000, 99000)),
    ("lost", (120000, 120000, 99000)),
    ("shipping", (120000, 120000, 99000)),
    ("withdrawn", (120000, 120000, 99000)),
    ("late", (120000, 120000, 99000)),
)
fixture = trial.sources
SERIES = trial.SERIES


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "fixture": digest(canonical(fixture())),
        "runner": digest(Path(__file__).read_bytes()),
        **{
            mod.__name__: digest(Path(mod.__file__).read_bytes())
            for mod in (client, inbox, preview, follow, pages, pages.carry, pages.wire)
        },
    }


def publisher(name, tables):
    observed = [[at, row.copy()] for at, row in tables]
    if name.startswith("gap_") and len(observed) > 1:
        del observed[1][1][trial.SKU]
    return {
        **{
            mode: client.publish(mode, SERIES, observed).decode()
            for mode in client.MODES
        },
        "table": preview.publish_table(SERIES, observed).decode(),
        "follow": "".join(
            pages.publish(SERIES, observed[max(i - 1, 0) : i + 1]).decode() + "\n"
            for i in range(len(observed))
        ),
    }


# Each reader gets its own persistent database, the publication and the same
# trusted observation time. Exit after commits and before returning any reply.
WORKER = """
import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from optional.catch_follow_shop_run import client, receive, need
at, jobs = client.decode(sys.stdin.buffer.read())
for key,body,user in jobs:
    response = receive(Path(key+'.db'),key,at,body,user)
    need(response == client.view("stored"))
os._exit(71)
"""


def receive(path, key, at, body, user=None):
    if key == "follow":
        return follow.handle(path, ["sync", at, at, body], user)
    raw = body.encode()
    if key == "table":
        raw = preview.read_table(SERIES, raw, at)
    return inbox.handle(path, "init" if user else "sync", at, at, raw, user)


def start(folder, at, jobs):
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-S", "-c", WORKER, str(ROOT)],
        cwd=folder,
        input=client.encode([at, jobs]),
        capture_output=True,
        timeout=6,
        check=False,
    )
    if proc.returncode != 71:
        raise RuntimeError(proc.stderr.decode("utf8", "replace")[-1000:])
    need(not proc.stdout and not proc.stderr)
    return proc.returncode


def recover(folder, key, at, body):
    path = folder / (key + ".db")
    repeated = receive(path, key, at, body)
    need(repeated == client.view("replay"))

    def take():
        if key == "follow":
            return follow.handle(path, ["take", at, at])
        return inbox.handle(path, "take", at, at)

    result, again = take(), take()
    need(again == client.view("empty") and result["status"] in ("review", "empty"))
    return {
        "replay": repeated,
        "ticket": result if result["status"] == "review" else None,
        "again": again,
    }


def visit(folder, name, order, tables, users, _cursors):
    tick = len(tables) - 1
    at = tables[-1][0]
    if not tick:
        for key in order:
            if key == "follow":
                del users[key]["mode"], users[key]["wait"]
            elif key in ("table", "run"):
                users[key]["mode"] = "run"
            elif key == "json":
                users[key]["mode"] = "json"
    public = trial.rec(publisher, name, tables)
    jobs = [
        [
            key,
            public[1]["html" if key == "poll" else key],
            users[key] if not tick else None,
        ]
        for key in order
        if (tick != 1 or key == "poll") and not (name == "lost" and tick == 2)
    ]
    crash = trial.rec(start, folder, at, jobs) if jobs else None
    readers = {key: trial.rec(recover, folder, key, at, body) for key, body, _ in jobs}
    return {"public": public, "crash": crash, "readers": readers}


def measure():
    # Leave the fresh store, socket and plugin target in their private /tmp root.
    # As with the database, place bulky stock files on the archives' filesystem.
    runtime = trial.old.lab.shop.rt
    unpack = runtime.unpack

    def split(dest):
        need(dest.parent == Path("/tmp") and dest.name.startswith("ow-wc-"))
        for suffix in (
            "wp-includes",
            "wp-admin",
            "wp-content/themes",
            "wp-content/plugins/woocommerce",
        ):
            target = Path(tmp) / suffix
            target.mkdir(parents=True)
            link = dest / "wordpress" / suffix
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target, target_is_directory=True)
        unpack(dest)

    with (
        TemporaryDirectory(dir=ROOT / "artifacts") as tmp,
        patch.object(runtime, "unpack", split),
        patch.multiple(trial, ARMS=ARMS, CASES=CASES, sources=sources, visit=visit),
    ):
        return trial.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    initial = sources()
    doc = measure()
    need(doc["sources"] == initial == sources())
    raw = canonical(doc)
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))

"""Exercise shared-file sync on a recorded private WooCommerce display host."""

import sys
from itertools import pairwise
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_board as board

from . import lantern_latch_pulse_gap_live_run as run
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

STEM = "lantern-latch-pulse-gap-board-screen"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "5000544393631371ea060a4d730adc5efbbcddf1feb58d1e00e0a2d32ce6d4e2"
PUBLISH, RECEIVE, FINISH, SOURCES = run.publish, run.receive, run.finish, run.sources
g, p = run.g, run.p


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return SOURCES() | {
        name: digest((ROOT / name).read_bytes())
        for name in (
            PLAN,
            "tools/lantern_latch_pulse_gap_board.py",
            "optional/lantern_latch_pulse_gap_board_screen_run.py",
        )
    }


def publish(name, tables):
    info, packets = PUBLISH(name, tables)
    sheets = [run.sheet(*row) for row in tables]
    raw = b"".join(
        g.build(run.SERIES, i, pair) + b"\n"
        for i, pair in enumerate(pairwise(sheets), 1)
    )
    packets["full"] = board.seal(raw).encode("ascii") + b"\n" + raw
    return info, packets


def receive(path, arm, t, at, raw, count):
    if arm != "full":
        return RECEIVE(path, arm, t, at, raw, count)
    entry = run.body(raw) | {"start": run.old.now()}
    db = run.private(path)
    head, lines = raw.split(b"\n", 1)
    token = head.decode("ascii")
    reply = board.sync(db, token, lines)
    cursor = board.cursor(db)
    need(
        cursor["offset"] == len(lines)
        and cursor["through"] == t
        and cursor["token"] == token
    )
    retry = board.sync(db, token, b"", cursor["offset"])
    saved = g.status(db)
    need(reply["receipt"] == retry["receipt"] == saved["receipt"])
    need(reply["pending"] == retry["pending"] == saved["pending"])
    entry.update(
        review=run.report(reply), duplicate=run.report(retry), saved=run.report(saved)
    )
    # Read the same committed closing prices as the local review, never the oracle.
    with p.locked(db, g.ROLE) as private:
        prices = private["prices"]
        need(private["through"] == t and private["pending"] == saved["pending"])
    with p.locked(path, "agent") as host:
        need(
            host["series"] == run.SERIES
            and host["head"][0] == 1
            and at > host["head"][1]
            and not host["pending"]
        )
        host.update(
            head=p.checkpoint(run.SERIES, t, at, prices),
            prices=prices,
            pending={
                k: {"total": v["total"], "origin": t, "through": t}
                for k, v in saved["pending"].items()
            },
        )
        entry["host"] = p.reply(host, "updated")
    return entry | {"end": run.old.now(), "blocked": False}


def finish(path, arm, t, raw):
    if arm != "full":
        return FINISH(path, arm, t, raw)
    # Existing host records claims and acknowledges before we replay the whole file.
    entry = FINISH(path, arm, t, b"")
    head, lines = raw.split(b"\n", 1)
    db = run.private(path)
    entry["replay"] = run.report(board.sync(db, head.decode("ascii"), lines))
    need(entry["saved"] == run.report(g.status(db)))
    return entry


def measure():
    with patch.multiple(
        run, sources=sources, publish=publish, receive=receive, finish=finish
    ):
        return run.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))

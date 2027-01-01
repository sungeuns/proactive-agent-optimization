"""Offline audit of recorded worker exits and uncommitted SQLite writes."""

import argparse
import json
import subprocess
import sys
from itertools import pairwise

from .catch_renew_crossing_woo import check, digest, same
from .catch_renew_onecheck_capture import ROOT

OUT = ROOT / "results/measured/catch-renew-onecheck-fault.json"
PIN = "88cbe6d8a32d1e3dfde30ca21849f00c203bdb443649f638f6957e9ae6cdd166"

# The order, exit status and primary log are fixed by the separate lab driver.
CASES = {
    "normal": (0, ["owner", "won", "emit"]),
    "insert": (73, ["uncommitted"]),
    "owner": (74, ["owner"]),
    "giveup": (74, ["owner"]),
    "long": (74, ["owner"]),
    "slow": (0, ["owner", "stale"]),
    "resolve": (73, ["uncommitted"]),
    "after": (75, ["owner", "won"]),
    "revoke": (0, ["owner", "stale"]),
    "replace": (0, ["owner", "stale"]),
}
RETRY = ("owner", "slow", "resolve")
FIELDS = {"mode", "codes", "start", "others", "primary", "followers", "phase", "check"}


def sources():
    return {
        p: digest((ROOT / p).read_bytes())
        for p in (
            "research/catch-renew-onecheck-fault-plan.ko.md",
            "optional/catch_renew_onecheck_fault_live.py",
            "tools/offerwatch_renew_onecheck.py",
            "tools/offerwatch_renew_duewatch_lease.py",
            "tools/offerwatch_renew_duewatch.py",
            "tools/offerwatch_renew_rechecktime.py",
            "tools/offerwatch_renew_rechecktime_agent.py",
        )
    }


def capture():
    check(not OUT.exists(), "fresh run only")
    stamp = sources()
    raw = subprocess.check_output(
        [sys.executable, "-B", "-S", "-m", "optional.catch_renew_onecheck_fault_live"],
        stdin=subprocess.DEVNULL,
        timeout=95,
    )
    same(stamp, sources(), "inputs")
    with OUT.open("x") as out:
        json.dump(
            {"sources": stamp, "trials": json.loads(raw)}, out, separators=(",", ":")
        )
    print(digest(OUT.read_bytes()))


def trace(events, start, ttl):
    """Validate response times, not unobserved instants of SQLite commits."""
    check(type(events) is list and 1 <= len(events) <= 4, "worker log")
    prev = start
    for event in events:
        check(type(event) is list and len(event) == 3, "event")
        at, state, due = event
        check(type(at) is int and at >= prev and type(state) is str, "clock")
        if state in ("owner", "wait"):
            check(type(due) is int and due - ttl <= at < due, "lease")
            if state == "owner":
                check(due - ttl >= prev, "premature grant")
        elif state in ("won", "stale"):
            check(due is None and at >= prev + 70, "simulated verification")
        elif state != "uncommitted":
            check(due is None, "unexpected deadline")
        prev = at
    return [e[1] for e in events]


def check_followers(mode, primary, followers, paths, start, ttl, won_at):
    # Verify this capture's race outcomes, including competing waiters whose
    # second request can observe either the replacement lease or its completion.
    if mode in ("normal", "after", "revoke"):
        same(
            paths, [["hold" if mode == "revoke" else "done"]] * 8, "terminal responses"
        )
        return None
    if mode in ("giveup", "long"):
        same(paths, [["wait"]] * 8, "no retry")
        until = primary[0][2]
        check(all(log[0][2] == until for log in followers), "wait deadline")
        check((until >= start + 1600) == (mode == "long"), "retry budget")
        return None

    retry = mode in RETRY
    i = int(retry)
    winners = [
        log for log, labels in zip(followers, paths, strict=True) if "owner" in labels
    ]
    check(len(winners) == 1, "single successor")
    winner = winners[0]
    same([e[1] for e in winner], ["wait"] * i + ["owner", "won", "emit"], "successor")
    handoff, _, due = winner[i]
    if retry:
        until = winner[0][2]
        if mode == "resolve":
            at = primary[0][0]
            check(
                start <= until - ttl <= at - 70 and at < until,
                "rolled back approval",
            )
        else:
            same(until, primary[0][2], "first lease")
        check(due - ttl >= until + 2, "premature takeover")
    elif mode == "replace":
        check(handoff < primary[0][2], "replacement before expiry")
    for log, labels in zip(followers, paths, strict=True):
        if retry:
            check(labels[0] == "wait" and log[0][2] == until, "shared first lease")
        if log is not winner:
            allowed = (
                (["wait", "wait"], ["wait", "done"])
                if retry
                else (["wait", "done"], ["done"])
            )
            check(labels in allowed, "follower path")
            if labels[i] == "wait":
                check(log[i][2] == due and log[i][0] <= won_at, "successor lease")
            if labels[-1] == "done":
                check(log[-1][0] >= won_at, "completion order")
        if labels[0] == "wait":
            check(log[1][0] >= log[0][2] + 2, "early retry")
    return handoff


def trial(row, mode, last):
    check(type(row) is dict and set(row) == FIELDS and row["mode"] == mode, "scene")
    code, path = CASES[mode]
    same(row["codes"], [code] + [0] * 8, "worker exits")
    same(row["check"], ["ok"], "recorded integrity check")
    start, others = row["start"], row["others"]
    check(
        type(start) is int and type(others) is int and last < start <= others,
        "scene order",
    )
    ttl = 3000 if mode == "long" else 600
    primary = row["primary"]
    if code == 73:
        # An uncommitted write prints one event and exits without flushing the
        # preceding local history. In resolve, only waiters record its lease.
        primary = [primary]
    same(trace(primary, start, ttl), path, "primary path")
    check(primary[0][0] <= others, "primary handshake")
    if mode in ("slow", "replace", "revoke"):
        check(primary[-1][0] >= others + 70, "resume handshake")
    else:
        check(primary[-1][0] <= others, "primary finished first")
    if code == 73:
        same(primary[0][2], "owner" if mode == "insert" else "won", "rollback point")
    if mode == "slow":
        check(primary[-1][0] >= primary[0][2] + 320, "late response")
    if mode in ("revoke", "replace"):
        check(primary[-1][0] < primary[0][2], "stale before expiry")

    followers = row["followers"]
    check(type(followers) is list and len(followers) == 8, "follower count")
    paths = [trace(log, others, ttl) for log in followers]
    logs = [primary, *followers]
    wins = [at for log in logs for at, state, _ in log if state == "won"]
    emits = [at for log in logs for at, state, _ in log if state == "emit"]
    expect = int(mode not in ("giveup", "long", "revoke"))
    check(
        len(wins) == expect and len(emits) == expect - int(mode == "after"),
        "approval and display attempts",
    )
    same(row["phase"], [["accepted" if wins else "open"]], "final ledger")
    finish = max(log[-1][0] for log in logs)
    check(finish < start + 1600, "processing target")
    for log in logs:
        for owner, decision in pairwise(log):
            if decision[1] == "won":
                check(
                    owner[1] == "owner" and decision[0] < owner[2], "expired decision"
                )

    handoff = check_followers(
        mode, primary, followers, paths, start, ttl, wins[0] if wins else None
    )
    return finish, {
        "approvals": len(wins),
        "emit_attempts": len(emits),
        "handoff_ms": None if handoff is None else handoff - start,
        "emit_ms": emits[0] - start if emits else None,
    }


def audit(doc):
    check(type(doc) is dict and set(doc) == {"sources", "trials"}, "document")
    same(doc["sources"], sources(), "inputs")
    rows = doc["trials"]
    check(type(rows) is list and len(rows) == len(CASES) * 2, "repetitions")
    by_mode = {mode: [] for mode in CASES}
    last = 0
    for row, mode in zip(rows, [*CASES, *reversed(CASES)], strict=True):
        last, result = trial(row, mode, last)
        by_mode[mode].append(result)
    runs = [run for pair in by_mode.values() for run in pair]
    return {
        "trials": len(rows),
        "processes": sum(len(row["codes"]) for row in rows),
        "intentional_exits": sum(row["codes"][0] != 0 for row in rows),
        "approvals": sum(run["approvals"] for run in runs),
        "emit_attempts": sum(run["emit_attempts"] for run in runs),
        "approved_without_emit": sum(
            run["approvals"] > run["emit_attempts"] for run in runs
        ),
        "by_mode": by_mode,
    }


def compute():
    raw = OUT.read_bytes()
    same(digest(raw), PIN, "recorded fault evidence")
    return audit(json.loads(raw))


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(json.dumps(compute(), indent=2))

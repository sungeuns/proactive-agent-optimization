"""Disposable, synthetic-only scheduling example. No network or delivery."""

import json
import multiprocessing
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
START = 1_800_000_000
PREFERRED = START + 4
# Preferred wake, permission to advance, permission to use a one-use signal.
RULES = {
    "first": (START, False, False),
    "scheduled": (PREFERRED, False, False),
    "end": (PREFERRED, True, False),
    "both": (PREFERRED, True, True),
}
CASES = ("steady", "short", "depleted", "stillAvailable")
CONTROLS = ("revoked", "crash", "changed", "wrongWatch", "failedCart", "during", "gone")
FIXTURE = """
const {fixture}=require('./examples/lantern/demo.cjs');
const {randomBytes}=require('node:crypto');
const [stage,now,watch]=process.argv.slice(1);
const data=fixture(stage,Number(now), key=>key==="c" && watch ? watch : randomBytes(16).toString("hex"));
console.log(JSON.stringify(data));
"""
# This is the same decision function as the Lantern CLI, with an injected
# virtual clock so running the example consumes no real waiting interval.
CHECK = """
const reader=require('./tools/lantern.cjs');
console.log(JSON.stringify(reader.run(require('node:fs').readFileSync(0,'utf8'),Number(process.argv[1]))));
"""


def invoke(args, doc=None):
    raw = json.dumps(doc).encode() if doc is not None else b""
    return json.loads(subprocess.check_output(args, input=raw, cwd=ROOT, timeout=15))


def timing(case, rule, now, label, check):
    at, early, limited = RULES[rule]
    row = {
        "label": label,
        "check": check,
        "read": now,
        "until": now + 2,
        "expires": START + 3 if case == "short" else None,
        "last": case in ("depleted", "stillAvailable"),
    }
    doc = {
        "now": now,
        "at": at,
        "lead": 2,
        "early": early,
        "limited": limited,
        "label": label,
        "check": check,
        "format": "json",
        "body": json.dumps(row),
    }
    py = invoke([sys.executable, "-I", "-B", "tools/lantern_timing_reader.py"], doc)
    js = invoke(["node", "tools/lantern_timing.cjs"], doc)
    if py != js or py["state"] not in ("now", "later"):
        raise ValueError("unusable schedule")
    return py["state"]


def enroll(db):
    db.execute("""CREATE TABLE jobs(
        scenario TEXT, rule TEXT, watch TEXT UNIQUE, label TEXT, consent TEXT,
        due INTEGER, state TEXT, attempts INTEGER DEFAULT 0, total INTEGER,
        PRIMARY KEY(scenario,rule))""")
    for case in CASES + CONTROLS:
        for rule in RULES if case in CASES else ("first",):
            obs = invoke(["node", "-e", FIXTURE, "cap", str(START), ""])
            g = obs["grant"]
            g["items"] = [g["items"][5]]
            when = timing(case, rule, START, g["label"], obs["first"]["check"])
            db.execute(
                """INSERT INTO jobs(scenario,rule,watch,label,consent,due,state)
                         VALUES (?,?,?,?,?,?,'pending')""",
                (
                    case,
                    rule,
                    g["watch"],
                    g["label"],
                    json.dumps(g),
                    START if when == "now" else PREFERRED,
                ),
            )
    db.commit()


def dispatch(db, row, now):
    case, rule, watch, label, raw = row
    grant = json.loads(raw)
    if (grant["watch"], grant["label"], grant["authorized"]) != (watch, label, True):
        return "unbound", None
    if case == "short" and now >= START + 3:
        return "expired", None
    if case == "depleted" and now >= PREFERRED:
        return "depleted", None
    stage = "spent" if case == "gone" else "cap"
    fresh = invoke(["node", "-e", FIXTURE, stage, str(now), watch])
    first = fresh["first"]
    if case == "changed":
        first["body"]["label"] = "NEW-LABEL"
    if (
        first["body"]["label"] != label
        or timing(case, rule, now, label, first["check"]) != "now"
    ):
        return "unbound", None
    cmd = ["node", "-e", CHECK, str(now)]
    choice = invoke(cmd, {"action": "choose", "grant": grant, "first": first})
    if choice.get("state") != "verify" or choice["id"] != grant["items"][0]["id"]:
        return "hold", None
    with db:
        if (
            db.execute(
                """UPDATE jobs SET attempts=1 WHERE watch=? AND label=?
                      AND state='claimed' AND attempts=0 AND consent=?""",
                (watch, label, raw),
            ).rowcount
            != 1
        ):
            return "hold", None
    if case == "wrongWatch":
        fresh["receipt"]["watch"] = "0" * 32
    if case == "failedCart":
        fresh["receipt"]["cart"]["coupon_applied"] = False
    if case == "during":
        with db:
            db.execute("UPDATE jobs SET state='revoked' WHERE watch=?", (watch,))
    result = invoke(cmd, dict(fresh, action="confirm", grant=grant))
    if (
        result.get("state") != "matched"
        or result["until"] <= now
        or result["id"] != choice["id"]
        or result["total"] != choice["minimum"]
    ):
        return "hold", None
    return "matched", result["total"]


def worker(path, phase, now, ready):
    with closing(sqlite3.connect(path, timeout=10)) as db:
        if phase == "enroll":
            return enroll(db)
        if phase == "revoke":
            with db:
                db.execute("UPDATE jobs SET state='revoked' WHERE scenario='revoked'")
            return
        jobs = db.execute(
            """SELECT scenario,rule,watch,label,consent FROM jobs
                        WHERE due=? AND state='pending'""",
            (now,),
        ).fetchall()
        if ready is not None:
            ready.wait(timeout=15)
        for row in jobs:
            if phase == "crash" and row[0] != "crash":
                continue
            _, _, watch, label, raw = row
            # Commit before acting. A crashed worker can lose this signal.
            with db:
                won = db.execute(
                    """UPDATE jobs SET state='claimed'
                    WHERE state='pending' AND due=? AND watch=? AND label=? AND consent=?""",
                    (now, watch, label, raw),
                ).rowcount
            if won:
                if phase == "crash":
                    os._exit(73)
                state, amount = dispatch(db, row, now)
                with db:
                    db.execute(
                        """UPDATE jobs SET state=?,total=? WHERE state='claimed'
                        AND watch=? AND label=? AND consent=?""",
                        (state, amount, watch, label, raw),
                    )


def launch(path, phase, now=START, count=1):
    context = multiprocessing.get_context("spawn")
    ready = context.Barrier(count) if count > 1 else None
    children = [
        context.Process(target=worker, args=(path, phase, now, ready))
        for _ in range(count)
    ]
    for process in children:
        process.start()
    for process in children:
        process.join()
    if any(p.exitcode != (73 if phase == "crash" else 0) for p in children):
        raise RuntimeError("clock worker failed")


def report(path):
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute("""SELECT scenario,rule,due,state,attempts,total
                           FROM jobs ORDER BY scenario,rule""")
        return [
            dict(
                zip(
                    ("case", "rule", "due", "state", "carts", "krw"),
                    (a, b, c - START, d, e, f),
                )
            )
            for a, b, c, d, e, f in rows
        ]


def main():
    if len(sys.argv) != 1:
        raise SystemExit("No arguments accepted")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "demo.sqlite"
        launch(path, "enroll")
        launch(path, "revoke")
        launch(path, "crash")
        for now in (START, PREFERRED):
            launch(path, "dispatch", now, 2)
        rows = report(path)
        for now in (START, PREFERRED):
            launch(path, "dispatch", now)
        if rows != report(path):
            raise RuntimeError("duplicate changed final state")
        print(
            json.dumps(
                {
                    "synthetic": True,
                    "externalDeliveries": 0,
                    "stableReplay": True,
                    "jobs": rows,
                }
            )
        )


if __name__ == "__main__":
    main()

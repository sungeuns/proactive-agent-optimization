"""Explicit opt-in crash lab on original board observations. No network or users."""

import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from tools import offerwatch_renew_keepsake as keeper

from . import catch_renew_keepsake_crash_cases as design
from .catch_renew_keepsake_crash_cases import check, digest, feed, same

WORKER = Path(__file__).with_name("catch_renew_keepsake_crash_worker.py").resolve()
SUFFIXES = ("", "-journal", "-wal", "-shm")
TEMP = "offerwatch-keepsake-"


def setup(db, journal):
    check(journal in design.JOURNALS and not db.exists(), "scratch DB")
    with closing(sqlite3.connect(db)) as conn:
        actual = conn.execute("PRAGMA journal_mode=" + journal).fetchone()[0]
        same(actual, journal, "journal mode")


def body(db):
    with closing(sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)) as conn:
        same(
            conn.execute("PRAGMA quick_check").fetchall(),
            [("ok",)],
            "structural integrity",
        )
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='snapshot'"
        ).fetchone():
            return None
        (row,) = conn.execute("SELECT head,payload FROM snapshot").fetchall()
        return row


def summary(db):
    row = body(db)
    return [digest(blob) for blob in row] if row else None


def advance(db, inputs, n, head=None):
    for raw, _, _ in inputs[:n]:
        head = keeper.advance(db, raw, head)
    return head


def baseline(inputs):
    with tempfile.TemporaryDirectory(dir="/tmp", prefix=TEMP) as tmp:
        db = Path(tmp) / "baseline.sqlite"
        setup(db, "delete")
        rows = []
        head = None
        for current in inputs:
            head = keeper.advance(db, current[0], head)
            stored, payload = body(db)
            same(stored.decode(), head.decode(), "stored marker")
            packet = keeper.restore(db, head, *current)
            rows.append(
                {
                    "head": head.decode(),
                    "payload": payload.hex(),
                    "packet": packet.decode(),
                }
            )
        return rows


def child(db, stage, prior, current):
    raw, issued, until = current
    job = {
        "raw": raw.decode(),
        "issued": issued,
        "until": until,
        "parent": os.getpid(),
        "stage": stage,
        "prior": prior.decode() if prior else None,
    }
    start = time.monotonic_ns()
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-S", WORKER, "--child"],
        env={"PATH": "/usr/bin:/bin", "HOME": str(db.parent)},
        cwd=db.parent,
        input=json.dumps(job).encode(),
        capture_output=True,
        timeout=10,
        check=False,
    )
    end = time.monotonic_ns()
    if result.returncode != (0 if stage == "retry" else -signal.SIGKILL):
        raise RuntimeError(result.stderr.decode()[:1500])
    return {
        "start": start,
        "end": end,
        "code": result.returncode,
        "events": [json.loads(x) for x in result.stdout.splitlines()],
    }


def inspect(db, prior, current, head):
    # All writers have exited. Open only disposable copies before the real restart.
    files = {}
    for suffix in SUFFIXES:
        source = db.with_name(db.name + suffix)
        if source.exists():
            data = source.read_bytes()
            files[suffix] = len(data)
            (db.parent / ("complete.sqlite" + suffix)).write_bytes(data)
    complete = db.parent / "complete.sqlite"
    result = {"bytes": files}
    if head is not None:
        backup = db.parent / "backup.sqlite"
        with (
            closing(
                sqlite3.connect(complete.as_uri() + "?mode=ro", uri=True)
            ) as source,
            closing(sqlite3.connect(backup)) as target,
        ):
            source.backup(target)
        result["backup"] = digest(keeper.restore(backup, head, *current))
        bare = db.parent / "bare.sqlite"
        bare.write_bytes(db.read_bytes())
        try:
            packet = keeper.restore(bare, head, *current)
            result["bare"] = digest(packet)
        except (ValueError, sqlite3.Error):
            result["bare"] = None
        retry = keeper.advance(bare, current[0], prior)
        result["bareRetry"] = digest(keeper.restore(bare, retry, *current))
    result["recovered"] = summary(complete)
    return result


def crash(inputs, reference, journal, rev, stage):
    with tempfile.TemporaryDirectory(dir="/tmp", prefix=TEMP) as tmp:
        db = Path(tmp) / "state.sqlite"
        setup(db, journal)
        prior = advance(db, inputs, rev - 1)
        current = inputs[rev - 1]
        lost = child(db, stage, prior, current)
        control = reference[rev - 1]["head"].encode() if stage == "committed" else None
        copies = inspect(db, prior, current, control)
        again = child(db, "retry", prior, current)
        restored = summary(db)
        marker = again["events"][-1][-1]["marker"].encode()
        final = advance(db, inputs[rev:], len(inputs) - rev, marker)
        return {
            "journal": journal,
            "rev": rev,
            "stage": stage,
            "lost": lost,
            "copies": copies,
            "again": again,
            "restored": restored,
            "final": digest(keeper.restore(db, final, *inputs[-1])),
        }


def challenge(inputs, other, journal):
    with tempfile.TemporaryDirectory(dir="/tmp", prefix=TEMP) as tmp:
        directory = Path(tmp)
        db = directory / "main.sqlite"
        setup(db, journal)
        four = advance(db, inputs, 4)
        old = directory / "old.sqlite"
        old.write_bytes(db.read_bytes())
        five = keeper.advance(db, inputs[4][0], four)
        other_db = directory / "other.sqlite"
        setup(other_db, journal)
        other_five = advance(other_db, other, 5)
        branch = directory / "branch.sqlite"
        setup(branch, journal)
        alternative = list(inputs)
        store, zone, revision, items = feed.u.catalog(inputs[2][0])
        same(items["OW-C"][4], 1, "real stock hold")
        items["OW-C"][4] = 0
        alternative[2] = (feed.u.render((store, zone, revision, items)), *inputs[2][1:])
        branch_five = advance(branch, alternative, 5)
        broken = directory / "broken.sqlite"
        data = bytearray(db.read_bytes())
        _, payload = body(db)
        check(data.count(payload) == 1, "payload location")
        position = data.index(payload) + len(payload) - 1
        data[position] ^= 1
        broken.write_bytes(data)
        # SQLite can still read this row. Its application-level bytes changed.
        damaged = summary(broken)
        lost = directory / "missing.sqlite"
        s, z, r, items = feed.u.catalog(inputs[4][0])
        items["OW-F"][2] += 1
        changed = feed.u.render((s, z, r, items))
        raw, at, end = inputs[4]
        next_raw = inputs[5][0]
        wrong = bytearray(five)
        wrong[-1] ^= 1
        tests = {
            "skip": (keeper.advance, old, next_raw, four),
            "older": (keeper.advance, db, inputs[3][0], five),
            "changedSame": (keeper.advance, db, changed, four),
            "wrongPriorRetry": (keeper.advance, db, raw, five),
            "noPrior": (keeper.advance, db, next_raw, None),
            "otherAdvance": (keeper.advance, db, other[5][0], five),
            "staleDB": (keeper.restore, old, five, raw, at, end),
            "staleCSV": (keeper.restore, db, five, *inputs[3]),
            "staleMarker": (keeper.restore, db, four, raw, at, end),
            "otherDB": (keeper.restore, other_db, five, raw, at, end),
            "otherCSV": (keeper.restore, db, five, *other[4]),
            "otherMarker": (keeper.restore, db, other_five, raw, at, end),
            "lostDB": (keeper.restore, lost, five, raw, at, end),
            "lostAdvance": (keeper.advance, lost, next_raw, five),
            "lostMarker": (keeper.restore, db, b"", raw, at, end),
            "lostCSV": (keeper.restore, db, five, b"", at, end),
            "changedCSV": (keeper.restore, db, five, changed, at, end),
            "badMarker": (keeper.restore, db, bytes(wrong), raw, at, end),
            "badPayload": (keeper.restore, broken, five, raw, at, end),
            "badAdvance": (keeper.advance, broken, next_raw, five),
            "branchDB": (keeper.restore, branch, five, raw, at, end),
            "branchAdvance": (keeper.advance, branch, next_raw, five),
            "branchMarker": (keeper.restore, db, branch_five, raw, at, end),
            "branchTogether": (keeper.restore, branch, branch_five, raw, at, end),
            "staleTogether": (keeper.restore, old, four, *inputs[3]),
            "staleNewClock": (keeper.restore, old, four, inputs[3][0], at, end),
            "retry": (keeper.advance, db, raw, four),
        }
        outcomes = {}
        for label, (function, path, *params) in tests.items():
            before = summary(path) if path.exists() else None
            try:
                output = function(path, *params)
                outcomes[label] = ["accepted", digest(output)]
            except (ValueError, sqlite3.Error) as exc:
                outcomes[label] = ["blocked", type(exc).__name__]
            same(
                summary(path) if path.exists() else None, before, "probe changed state"
            )
        return {
            "journal": journal,
            "damaged": damaged,
            "outcomes": outcomes,
            "branchHead": branch_five.decode(),
            "branchPacket": keeper.restore(branch, branch_five, raw, at, end).decode(),
        }


def run(probe):
    if not probe and design.OUT.exists():
        raise FileExistsError(design.OUT)
    before = design.sources()
    streams = {k: design.store(k)[0] for k in design.STORES}
    runs = []
    for mode in design.STORES:
        inputs = streams[mode]
        other = streams["repeat" if mode == "first" else "first"]
        ref = baseline(inputs)
        cases = []
        challenges = []
        for journal in design.JOURNALS:
            challenges.append(challenge(inputs, other, journal))
            for rev in (1, 3) if probe else design.REVS:
                for stage in design.STAGES:
                    row = crash(inputs, ref, journal, rev, stage)
                    cases.append(row)
                    print(
                        mode,
                        journal,
                        rev,
                        stage,
                        row["copies"]["bytes"],
                        "backup" in row["copies"] and row["copies"]["bare"] is not None,
                        flush=True,
                    )
        runs.append(
            {"mode": mode, "reference": ref, "cases": cases, "challenges": challenges}
        )
        if probe:
            print([c["outcomes"]["branchDB"] for c in challenges])
            return
    same(before, design.sources(), "sources changed")
    with design.OUT.open("x") as f:
        json.dump(
            {
                "sources": before,
                "parent": os.getpid(),
                "sqlite": sqlite3.sqlite_version,
                "runs": runs,
            },
            f,
            separators=(",", ":"),
        )
    print(digest(design.OUT.read_bytes()))


if __name__ == "__main__":
    if sys.argv[1:] not in (["--probe"], ["--run"]):
        raise SystemExit("Use --probe or --run")
    run(sys.argv[1] == "--probe")

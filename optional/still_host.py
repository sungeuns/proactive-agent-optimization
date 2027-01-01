"""Restart real Node-RED over a single interrupted, one-cart-per-watch SQLite store."""

import argparse
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from hashlib import sha256
from pathlib import Path

if __package__:
    from . import dispatch_host as original
else:
    # Standalone only under the isolated runner, with explicit read-only binds.
    if Path(__file__).resolve() != Path("/lab/optional/still_host.py"):
        raise RuntimeError("Use python3 -m optional.still_host")
    sys.path.insert(0, "/lab/optional")
    import dispatch_host as original

ROOT = original.ROOT
OUT = original.REPORT.with_name("still-host.json")
CODE = (
    *original.CODE,
    "optional/still_host.py",
    "optional/still_host/publish.cjs",
    "optional/still_host/receiver.cjs",
    "optional/still_host/run.cjs",
    "research/still-host-plan.ko.md",
)
METHODS = ("whole", "rounded", "continuous")
SCENARIOS = (
    "changed",
    "again",
    "supersede",
    "past",
    "current",
    "oneWon",
    "stock",
    "return",
    "revoked",
    "missing",
    "omitted",
    "behind",
    "other",
    "bindings",
    "expired",
)
REUSE = {"again": "changed", "past": "changed", "current": "supersede"}
PENDING = [i for i in range(128) if i % 8 in (0, 1, 7)]
CANCELLED = list(range(7, 128, 16))
now = original.now
encode = original.encode
DDL = """
CREATE UNIQUE INDEX one_cart ON carts(id);
CREATE TABLE edition(slot INTEGER PRIMARY KEY,nonce TEXT, original TEXT,head TEXT);
CREATE TABLE authority(slot INTEGER PRIMARY KEY,revision INTEGER);
CREATE TABLE receipts(id TEXT PRIMARY KEY,nonce TEXT,receipt TEXT,config TEXT,saved TEXT);
CREATE TRIGGER bind_pending AFTER UPDATE OF pending ON grants
WHEN NEW.pending IS NOT NULL AND OLD.pending IS NULL
BEGIN
    INSERT INTO receipts SELECT NEW.id,nonce,NEW.pending,NEW.policy,NEW.checkpoint
    FROM edition WHERE slot=1;
END;
"""


def require(ok):
    if not ok:
        raise ValueError("Unexpected local restart evidence")


def digest(text):
    return sha256(text.encode()).hexdigest()


def hashes():
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in CODE}


def seller_terms(edit):
    rows = []
    for i in range(128):
        p = original.price("A", i)
        g = i % 8
        fee = 301 if edit == "initial" or g == 4 else 300 if g == 0 else 299
        if edit in ("changed", "supersede") and g == 0:
            fee = 302
        if edit in ("oneWon", "supersede") and g == 1:
            fee = 300
        if edit == "stock" and g == 7:
            p = fee = None
        rows.append([f"P{i + 1}", p, fee])
    return rows


def publication(t, case, at):
    edits = [(t["first"], "initial"), (t["first"] + 1, "initial"), (t["sale"], "sale")]
    if case == "return":
        edits.extend([(at - 1, "changed"), (at, "sale")])
    elif case == "supersede":
        edits.extend([(t["changedAt"], "changed"), (at, case)])
    elif case not in ("original", "revoked", "other", "bindings"):
        edits.append((at, case))
    # Keep the private exact history outside the receiver. Two controls mask
    # the very last fee edit at the issuer, once with and once without warning.
    snapshots = [
        seller_terms("oneWon" if edit in ("missing", "omitted", "behind") else edit)
        for _, edit in edits
    ]
    reference = []
    for i in PENDING:
        values = [snapshot[i] for snapshot in snapshots]
        last = max(n + 1 for n, v in enumerate(values) if n == 0 or v != values[n - 1])
        reference.append([*values[-1], last])
    if case in ("missing", "omitted"):
        snapshots[-1] = snapshots[-2]
    if case == "behind":
        edits.pop()
        snapshots.pop()
    payload = {
        "market": original.market("A"),
        "until": t["until"],
        "nonce": "0" * 32 if case == "other" else t["nonce"],
        "complete": case != "missing",
        "edits": [
            [when, rows] for (when, _), rows in zip(edits, snapshots, strict=True)
        ],
    }
    return subprocess.check_output(
        ["/lab/node", "/lab/optional/still_host/publish.cjs"],
        input=encode(payload),
        text=True,
        timeout=4,
    ), reference


def cart_state(db):
    rows = [list(r) for r in db.execute("SELECT * FROM carts ORDER BY id")]
    return [len(rows), digest(encode(rows))]


def evidence():
    # Independent process reads the SQLite rows after Node-RED exits.
    result = {}
    for method in METHODS:
        with closing(sqlite3.connect(method + ".db")) as db:
            pending = db.execute(
                "SELECT count(*) FROM grants WHERE pending IS NOT NULL"
            ).fetchone()[0]
            head = db.execute("SELECT head FROM edition").fetchone()[0]
            result[method] = {
                "pending": pending,
                "live": db.execute("SELECT revision FROM authority").fetchone()[0],
                "head": digest(head),
                "carts": cart_state(db),
                "inbox": [
                    list(row) for row in db.execute("SELECT * FROM inbox ORDER BY id")
                ],
                "revoked": [
                    r[0]
                    for r in db.execute(
                        "SELECT id FROM grants WHERE revoked=1 ORDER BY id"
                    )
                ],
            }
    return result


def seed():
    with closing(sqlite3.connect(original.DB)) as db:
        db.executescript(original.DDL + DDL)
    start = now() - 1
    t = {
        "start": start,
        "until": start + 180000,
        "mode": "disk",
        "campaign": "A",
        "nonce": secrets.token_hex(16),
    }
    original.register("A", start, t["until"])
    t["first"] = now()
    first = original.catalog("A", 1, t["first"], t["until"])
    t["logs"] = [original.boot("disk", "A", "first", first)]
    original.revoke("A", range(5, 128, 8))
    t["sale"] = now()
    sale = original.catalog("A", 3, t["sale"], t["until"])
    packet, _ = publication(t, "original", t["sale"])
    require(json.loads(packet)["offer"] == sale)
    with closing(sqlite3.connect(original.DB)) as db, db:
        db.execute("INSERT INTO edition VALUES(1,?,?,?)", (t["nonce"], packet, packet))
    t["logs"].append(original.boot("disk", "A", "sale", sale))
    with closing(sqlite3.connect(original.DB)) as db:
        t["receipts"] = [
            [key, n, receipt, config == policy, saved == checkpoint]
            for key, n, receipt, config, policy, saved, checkpoint in db.execute(
                "SELECT id,nonce,receipt,config,policy,saved,checkpoint FROM receipts JOIN grants USING(id) ORDER BY id"
            )
        ]
    return t


def prepare_copy(case):
    for method in METHODS:
        path = method + ".db"
        if case not in (*REUSE, "supersede"):
            shutil.copyfile(original.DB, path)
        with closing(sqlite3.connect(path)) as db, db:
            head = (
                5
                if case in ("supersede", "past", "current", "return")
                else 3
                if case in ("revoked", "other", "bindings")
                else 4
            )
            db.execute("INSERT OR REPLACE INTO authority VALUES(1,?)", (head,))
            if case in ("revoked", "supersede"):
                db.executemany(
                    "UPDATE grants SET revoked=1 WHERE id=?",
                    [(f"A{i:03}",) for i in CANCELLED],
                )
            if case == "bindings":
                db.execute(
                    "UPDATE grants SET checkpoint=(SELECT checkpoint FROM grants WHERE id='A016') WHERE id='A000'"
                )
                db.execute(
                    "UPDATE grants SET policy=(SELECT policy FROM grants WHERE id='A017') WHERE id='A001'"
                )
                db.execute("UPDATE grants SET pending=? WHERE id='A007'", ("0" * 64,))
                db.execute("UPDATE receipts SET nonce=? WHERE id='A008'", ("0" * 32,))


def local():
    require(
        ROOT == Path("/lab")
        and Path.cwd() == Path("/tmp/lab")
        and os.environ["HOME"] == "/tmp/home"
    )
    trial = seed()
    pubs = {}
    branches = []
    for case in SCENARIOS:
        prepare_copy(case)
        if case == "expired":
            time.sleep(max(0, (trial["sale"] + original.AGE - now()) / 1000))
        if case in REUSE:
            source, reference = pubs[REUSE[case]]
            if case == "past":
                reference = pubs["supersede"][1]
        else:
            at = now()
            if case == "changed":
                trial["changedAt"] = at
            (source, reference) = pubs[case] = publication(trial, case, at)
        Path("offer.txt").write_text(source)
        Path("observation.json").write_text("")
        start = now()
        subprocess.run(
            [
                "/lab/node",
                "--disable-warning=ExperimentalWarning",
                "/lab/optional/still_host/run.cjs",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=18,
        )
        end = now()
        observation = json.loads(Path("observation.json").read_bytes())
        branches.append(
            {
                "case": case,
                "reference": reference,
                "issued": json.loads(json.loads(source)["offer"])[4],
                "start": start,
                "end": end,
                **observation,
                "db": evidence(),
            }
        )
    return {
        "trial": trial,
        "branches": branches,
        "red": "5.0.12",
        "node": subprocess.check_output(["/lab/node", "--version"], text=True).strip(),
    }


def measure(modules):
    modules = modules.resolve(strict=True)
    require(
        json.loads((modules / "node-red/package.json").read_text())["version"]
        == "5.0.12"
    )
    binds = [
        ("/usr", "/usr"),
        (Path(shutil.which("node")).resolve(), "/lab/node"),
        (modules, "/lab/node_modules"),
    ]
    binds.extend((ROOT / name, "/lab/" + name) for name in CODE)
    command = [
        shutil.which("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dir",
        "/tmp/home",
        "--dir",
        "/tmp/lab",
    ]
    for src, dst in binds:
        command.extend(["--ro-bind", src, dst])
    command.extend(
        [
            "--chdir",
            "/tmp/lab",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp/home",
            "--setenv",
            "PATH",
            "/lab:/usr/bin",
            "--setenv",
            "NODE_RED_DISABLE_TELEMETRY",
            "true",
            "--",
            "/usr/bin/python3",
            "-IB",
            "/lab/optional/still_host.py",
            "--local",
        ]
    )
    return json.loads(
        subprocess.check_output(command, env={}, stdin=subprocess.DEVNULL, timeout=80)
    )


def expected(trial, name, issued):
    """Reconstruct the exact private ledger and the public file without Node."""
    case = REUSE.get(name, name)
    rev = (
        3
        if case in ("original", "revoked", "bindings", "other", "behind")
        else 5
        if case in ("return", "supersede")
        else 4
    )
    rows = []
    markers = []
    reference = []
    for i in range(128):
        g = i % 8
        item = f"P{i + 1}"
        p = 9700 + 500 * (i % 7)
        fee = [300, 299, 299, 299, 301, 299, 299, 299][g]
        marker = 1 if g == 4 else 3
        if g == 0 and case in ("changed", "supersede"):
            fee, marker = 302, 4
        if g == 0 and case == "return":
            marker = 5
        if g == 1 and case in ("oneWon", "supersede"):
            fee, marker = 300, rev
        if g == 7 and case == "stock":
            p = fee = None
            marker = 4
        rows.append([item, p, None if p is None else ((p + fee + 499) // 500) * 500])
        markers.append(marker)
        if i in PENDING:
            if g == 1 and case in ("omitted", "missing", "behind"):
                fee, marker = 300, 4
            if g == 1 and name == "past":
                fee, marker = 300, 5
            reference.append([item, p, fee, marker])
    wire = encode(
        {
            "nonce": "0" * 32 if name == "other" else trial["nonce"],
            "complete": case != "missing",
            "offer": encode(
                [
                    "rung-1",
                    "T",
                    ["store", "A", "KRW", "one"],
                    rev,
                    issued,
                    trial["until"],
                    rows,
                    500,
                ]
            ),
            "changed": markers,
        }
    )
    return digest(wire), reference


def allowed(i, case, method):
    if case in ("other", "expired", "missing", "past", "behind"):
        return False
    if case == "bindings":
        return i not in (0, 1, 7, 8)
    if case == "revoked":
        return i not in CANCELLED
    if method == "whole":
        return False
    if case == "stock":
        return i % 8 != 7
    if case in ("supersede", "current"):
        return i not in CANCELLED and i % 8 != 0 and (method == "rounded" or i % 8 != 1)
    if case in ("changed", "again"):
        return i % 8 != 0
    if method == "rounded" or case == "omitted":
        return True
    return i % 8 != (1 if case == "oneWon" else 0)


def grade(logs):
    require(logs["red"] == "5.0.12" and logs["node"].startswith("v24."))
    t = logs["trial"]
    first, sale = t["logs"]
    require(t["mode"] == "disk" and t["campaign"] == "A")
    require(t["start"] < t["first"] < t["sale"] and t["until"] == t["start"] + 180000)
    require(first["phase"] == "first" and sale["phase"] == "sale")
    require(first["end"] <= t["sale"] and sale["end"] <= t["changedAt"])
    for record in (first, sale):
        original.grade(t, record, t["changedAt"])
    require(len(t["nonce"]) == 32 and int(t["nonce"], 16) > 0)
    require(
        t["receipts"]
        == [[f"A{i:03}", t["nonce"], sale["body"], True, True] for i in PENDING]
    )
    carts = [[f"A{i:03}", *rest] for i, *rest in sale["carts"]]
    require(len(carts) == 80 and len({r[0] for r in carts}) == 80)
    immutable = [80, digest(encode(carts))]
    due = t["sale"] + 15000
    issued = {"original": t["sale"]}
    heads = {"original": expected(t, "original", t["sale"])[0]}
    summary = {}
    previous = sale["end"]
    initial = {}
    for branch, case in zip(logs["branches"], SCENARIOS, strict=True):
        require(branch["case"] == case and branch["reads"] == branch["calls"] == 1)
        start, end = branch["start"], branch["end"]
        require(
            previous <= start <= branch["at"] <= branch["ended"] <= end < t["until"]
        )
        require((end < due) if case != "expired" else branch["issued"] >= due)
        published = branch["issued"]
        if case in REUSE:
            require(published == issued[REUSE[case]])
        elif case in ("revoked", "other", "bindings", "behind"):
            require(published == t["sale"])
        else:
            require(previous <= published <= start)
        if case == "changed":
            require(published == t["changedAt"])
        issued[case] = published
        previous = end
        heads[case], truth = expected(t, case, published)
        require(branch["body"] == heads[case] and branch["reference"] == truth)
        valid = case not in ("past", "other", "missing", "behind")
        head = (
            heads[case]
            if valid
            else heads["supersede" if case == "past" else "original"]
        )
        revoked = list(range(5, 128, 8))
        if case in ("supersede", "past", "current", "revoked"):
            revoked += CANCELLED
        summary[case] = {}
        require(set(branch["db"]) == set(branch["results"]) == set(METHODS))
        for method in METHODS:
            observed = branch["results"][method]
            db = branch["db"][method]
            require(
                db["live"]
                == (
                    3
                    if case in ("revoked", "bindings", "other")
                    else 5
                    if case in ("supersede", "return", "past", "current")
                    else 4
                )
            )
            require(
                db["pending"] == 0 and db["head"] == head and db["carts"] == immutable
            )
            require(db["revoked"] == [f"A{i:03}" for i in sorted(revoked)])
            require(
                branch["at"] <= observed["readAt"] <= branch["ended"]
                and observed["ok"] is valid
            )
            shown = [i for i in PENDING if allowed(i, case, method)]
            require(observed["visible"] == [f"A{i:03}" for i in shown])
            if case in (*REUSE, "supersede"):
                require(db["inbox"] == initial[method])
                require(observed["added"] == observed["dropped"] == 0)
            else:
                require(
                    len(db["inbox"]) == len(shown) == observed["added"]
                    and observed["dropped"] == 48 - len(shown)
                )
                for row, i in zip(db["inbox"], shown, strict=True):
                    key, item, total, stamp, deadline = row
                    require(
                        [key, item, total]
                        == [
                            f"A{i:03}",
                            f"P{i + 1}",
                            9700 + 500 * (i % 7) + (300 if i % 8 == 0 else 299),
                        ]
                    )
                    require(
                        branch["at"] <= stamp <= observed["readAt"] < deadline == due
                    )
            if case == "changed":
                initial[method] = db["inbox"]
            wrong = interrupted = 0
            by_key = {row[0]: row for row in db["inbox"]}
            for i, (sku, unit, fee, edit) in zip(PENDING, truth, strict=True):
                if i in shown:
                    row = by_key[f"A{i:03}"]
                    require(
                        row[1] == sku
                        and row[4] > observed["readAt"]
                        and i not in revoked
                    )
                    if unit is None or row[2] != unit + fee:
                        wrong += 1
                    elif edit > 3:
                        interrupted += 1
            summary[case][method] = {
                "visible": len(shown),
                "wrong": wrong,
                "interrupted": interrupted,
                "added": observed["added"],
            }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", type=Path, metavar="NODE_MODULES")
    parser.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.local:
        print(encode(local()))
        return
    if args.measure:
        logs = measure(args.measure)
        data = {"hashes": hashes(), "summary": grade(logs), "logs": logs}
        if OUT.exists():
            print("Repeat complete. Original observations retained.")
        else:
            with OUT.open("x") as f:
                f.write(encode(data) + "\n")
    else:
        data = json.loads(OUT.read_bytes())
        require(data["hashes"] == hashes() and data["summary"] == grade(data["logs"]))
    print(
        "128 watches, 80 carts, 48 pending. Rows: visible / wrong / interrupted. Methods:",
        *METHODS,
    )
    for name, row in data["summary"].items():
        print(
            name,
            *[
                "/".join(
                    str(row[k][field]) for field in ("visible", "wrong", "interrupted")
                )
                for k in METHODS
            ],
        )


if __name__ == "__main__":
    main()

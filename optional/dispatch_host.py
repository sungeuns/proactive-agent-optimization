"""Exercise a single public Node-RED read across private, one-use local carts."""

import argparse
import itertools
import json
import os
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/measured/dispatch-host.json"
CODE = (
    "optional/dispatch_host.py",
    "optional/dispatch_host/flow.json",
    "optional/dispatch_host/receiver.cjs",
    "optional/dispatch_host/run.cjs",
    "tools/stamp.js",
    "tools/rung.js",
    "tools/stamp_agent.cjs",
    "tools/rejoin_agent.cjs",
    "tools/frontier_agent.cjs",
    "tools/frontier.js",
)
DB = Path("private.db")
METHOD = "rung-1/totalJSON/500"
AGE = 15000
WIDTH = 128
PHASES = ("first", "sale", "resume", "repeat")
CONTROLS = ("updated", "late")
DDL = """
CREATE TABLE grants(id TEXT PRIMARY KEY, campaign TEXT, policy TEXT, revoked INT DEFAULT 0,
                   checkpoint TEXT, pending TEXT);
CREATE TABLE carts(id TEXT, item TEXT, unit INT, total INT, fee INT, observed INT);
CREATE TABLE inbox(id TEXT PRIMARY KEY, item TEXT, total INT, accepted INT, deadline INT);
"""


def require(test):
    if not test:
        raise ValueError("Unexpected Node-RED local dispatch observation")


def encode(obj):
    return json.dumps(obj, separators=(",", ":"))


def now():
    return time.time_ns() // 1000000


def market(campaign):
    return ["store", campaign, "KRW", "one"]


def price(campaign, i):
    return 9700 + 500 * ((i + (campaign == "B")) % 7)


def catalog(campaign, revision, at, until):
    rows = []
    for i in range(WIDTH):
        p = price(campaign, i)
        fee = 301 if revision == 1 or i % 8 == 4 else 300 if i % 8 == 0 else 299
        if revision == 4 and i % 8 == 0:
            fee = 302
        rows.append(["P" + str(i + 1), p, ((p + fee + 499) // 500) * 500])
    return encode(["rung-1", "T", market(campaign), revision, at, until, rows, 500])


def register(campaign, start, until):
    with closing(sqlite3.connect(DB)) as db, db:
        for i in range(WIDTH):
            key = f"{campaign}{i:03}"
            cfg = {
                "approved": True,
                "localId": key,
                "item": f"P{i + 1}",
                "market": market(campaign),
                "budget": price(campaign, i) + 300 - int(i % 8 == 6),
                "method": METHOD,
                "registered": start,
                "until": until,
                "maxAge": AGE,
                "feeAge": AGE,
                "reserve": 100,
                "checks": 1,
            }
            db.execute(
                "INSERT INTO grants(id,campaign,policy) VALUES(?,?,?)",
                (key, campaign, encode(cfg)),
            )


def revoke(campaign, ids):
    with closing(sqlite3.connect(DB)) as db, db:
        for i in ids:
            cursor = db.execute(
                "UPDATE grants SET revoked=1 WHERE id=?", (f"{campaign}{i:03}",)
            )
            require(cursor.rowcount == 1)


def capture(campaign, text):
    with closing(sqlite3.connect(DB)) as db:

        def rows(table):
            data = db.execute(
                "SELECT * FROM " + table + " WHERE substr(id,1,1)=? ORDER BY id,rowid",
                (campaign,),
            )
            return [[int(key[1:]), *rest] for key, *rest in data]

        flags = []
        for i, _, _, revoked, saved, pending in rows("grants"):
            s = json.loads(saved)["state"]
            require(i == len(flags))
            if pending:
                require(pending == sha256(text.encode()).hexdigest())
            flags.append(
                str(s["memory"]["rev"])
                + str(s["spent"])
                + str(int(s["done"]))
                + str(int(bool(pending)))
                + str(revoked)
            )
        read_at = now()
        visible = [
            int(key[1:])
            for (key,) in db.execute(
                "SELECT i.id FROM inbox AS i JOIN grants AS g ON i.id=g.id "
                "WHERE g.campaign=? AND g.revoked=0 AND i.accepted<=? AND i.deadline>? ORDER BY i.id",
                (campaign, read_at, read_at),
            )
        ]
        return {
            "flags": "".join(flags),
            "carts": rows("carts"),
            "inbox": rows("inbox"),
            "read_at": read_at,
            "visible": visible,
        }


def boot(mode, campaign, phase, text):
    Path("offer.txt").write_text(text)
    Path("observation.json").write_bytes(b"")
    Path("source.json").write_bytes(b"")
    start = now()
    cmd = [
        "/lab/node",
        "--disable-warning=ExperimentalWarning",
        "/lab/optional/dispatch_host/run.cjs",
        mode,
        campaign,
        phase,
    ]
    child = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, timeout=18)
    end = now()
    require(child.returncode == (71 if campaign == "A" and phase == "sale" else 0))
    source = json.loads(Path("source.json").read_text())
    require(source["text"] == text)
    result = None
    if child.returncode == 0:
        result = json.loads(Path("observation.json").read_text())
    return dict(
        phase=phase,
        start=start,
        end=end,
        at=source["at"],
        reads=source["reads"],
        calls=source["calls"],
        code=child.returncode,
        body=sha256(text.encode()).hexdigest(),
        result=result,
        **capture(campaign, text),
    )


def local():
    require(
        Path.cwd() == Path("/tmp/lab")
        and str(ROOT) == "/lab"
        and os.environ["HOME"] == "/tmp/home"
    )
    trials = []
    for mode in ("ram", "immediate", "disk"):
        with closing(sqlite3.connect(DB)) as db:
            db.executescript(DDL)
        for campaign in ("A", "B"):
            start = now() - 1
            until = start + 180000
            register(campaign, start, until)
            first = now()
            logs = [boot(mode, campaign, "first", catalog(campaign, 1, first, until))]
            revoke(campaign, range(5, WIDTH, 8))
            sale = now()
            text = catalog(campaign, 3, sale, until)
            logs.append(boot(mode, campaign, "sale", text))
            if campaign == "A":
                if mode == "disk":
                    shutil.copyfile(DB, "interrupted.db")
                    saved = (text, sale, until)
                revoke(campaign, range(7, WIDTH, 16))
            for phase in ("resume", "repeat"):
                logs.append(boot(mode, campaign, phase, text))
            trials.append(
                {
                    "mode": mode,
                    "campaign": campaign,
                    "start": start,
                    "until": until,
                    "first": first,
                    "sale": sale,
                    "logs": logs,
                }
            )
        DB.rename(mode + ".db")
    text, sale, until = saved
    controls = []
    updated = now()
    for phase in CONTROLS:
        shutil.copyfile("interrupted.db", DB)
        if phase == "late":
            time.sleep(max(0, (sale + AGE - now()) / 1000))
        controls.append(
            boot(
                "disk",
                "A",
                phase,
                text if phase == "late" else catalog("A", 4, updated, until),
            )
        )
    return {
        "node": subprocess.check_output(["/lab/node", "--version"], text=True).strip(),
        "red": "5.0.12",
        "trials": trials,
        "updated": updated,
        "controls": controls,
    }


def hashes():
    return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in CODE}


def measure(modules):
    modules = modules.resolve(strict=True)
    require(
        json.loads((modules / "node-red/package.json").read_bytes())["version"]
        == "5.0.12"
    )
    binds = [
        ("/usr", "/usr"),
        (Path(shutil.which("node")).resolve(), "/lab/node"),
        (modules, "/lab/node_modules"),
    ]
    binds.extend((ROOT / p, "/lab/" + p) for p in CODE)
    cmd = [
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
    for src, dest in binds:
        cmd.extend(["--ro-bind", src, dest])
    cmd.extend(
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
            "/lab/optional/dispatch_host.py",
            "--local",
        ]
    )
    return json.loads(
        subprocess.check_output(cmd, env={}, stdin=subprocess.DEVNULL, timeout=110)
    )


def grade(trial, log, updated):
    mode, c = trial["mode"], trial["campaign"]
    sale, first, end = trial["sale"], trial["first"], trial["until"]
    phase = log["phase"]
    start = phase == "first"
    control = phase in CONTROLS
    crash = c == "A" and phase == "sale"
    changed = phase == "updated"
    rev = 1 if start else 4 if changed else 3
    published = first if start else updated if changed else sale
    text = catalog(c, rev, published, end)
    require(log["body"] == sha256(text.encode()).hexdigest())
    require(log["reads"] == log["calls"] == 1)
    require(published <= log["start"] <= log["at"] <= log["end"] < end)
    require(log["code"] == (71 if crash else 0))
    require((log["at"] >= published + AGE) == (phase == "late"))
    due = sale + AGE
    flags = []
    carts = []
    inbox = []
    visible = []
    for i in range(WIDTH):
        group = i % 8
        withdrawn = not start and group == 5
        after = c == "A" and phase in ("resume", "repeat") and i % 16 == 7
        spent = not start and group not in (4, 5, 6)
        done = spent and group in (0, 1, 7)
        pending = crash and done and mode == "disk"
        step = 1 if start or withdrawn else 4 if changed and not spent else 3
        flags.append(
            f"{step}{int(spent)}{int(done)}{int(pending)}{int(withdrawn or after)}"
        )
        item = "P" + str(i + 1)
        p = price(c, i)
        if spent:
            fee = 300 if group == 0 else 301 if group == 3 else 299
            nums = [None] * 3 if group == 2 else [p, p + fee, fee]
            carts.append([i, item, *nums])
            if (
                done
                and not control
                and (
                    c == "B"
                    or (mode == "immediate" and i != 127)
                    or (phase != "sale" and mode == "disk" and not after)
                )
            ):
                inbox.append([i, item, p + fee])
                if not after:
                    visible.append(i)
    require(log["end"] <= log["read_at"] < end and log["visible"] == visible)
    require(log["flags"] == "".join(flags))
    require([r[:5] for r in log["carts"]] == carts)
    require([r[:3] for r in log["inbox"]] == inbox)
    if not start:
        sale_log = trial["logs"][1]
        require(
            all(
                len(r) == 6 and sale_log["at"] <= r[5] <= sale_log["end"] and r[5] < due
                for r in log["carts"]
            )
        )
        require(log["carts"] == sale_log["carts"])
    if inbox:
        emitted = trial["logs"][1 if c == "B" or mode == "immediate" else 2]
        require(log["read_at"] < due)
        require(log["inbox"] == emitted["inbox"])
        require(
            all(
                len(r) == 5
                and r[4] == due
                and emitted["at"] <= r[3] <= emitted["end"] < due
                for r in log["inbox"]
            )
        )
    if crash:
        require(log["result"] is None)
        return
    if start:
        counts = {"held": 128}
    elif phase == "sale":
        counts = {"held": 32, "unavailable": 16, "changed": 16, "reported": 48}
    else:
        counts = {
            "closed": 72 if c == "A" and not control else 80,
            "held" if changed else "duplicate": 32,
        }
    delivered = (
        48
        if phase == "sale"
        else 40
        if mode == "disk" and phase == "resume" and c == "A"
        else 0
    )
    dropped = 48 if control else 8 if delivered == 40 else 0
    result = log["result"]
    require(log["at"] <= result["ended"] <= log["end"])
    require(result["reads"] == result["calls"] == 1)
    require(
        result["counts"]
        == {"counts": counts, "delivered": delivered, "dropped": dropped}
    )


def report(logs):
    require(logs["red"] == "5.0.12" and logs["node"].startswith("v24."))
    trials = logs["trials"]
    require(
        [(t["mode"], t["campaign"]) for t in trials]
        == [(m, c) for m in ("ram", "immediate", "disk") for c in ("A", "B")]
    )
    summary = {}
    for trial in trials:
        boots = trial["logs"]
        require(tuple(row["phase"] for row in boots) == PHASES)
        require(
            trial["start"] < trial["first"] < trial["sale"]
            and trial["until"] == trial["start"] + 180000
        )
        require(boots[0]["end"] <= trial["sale"])
        require(all(a["end"] <= b["start"] for a, b in itertools.pairwise(boots)))
        for row in boots:
            grade(trial, row, logs["updated"])
        summary[trial["mode"] + "-" + trial["campaign"]] = {
            "watches": WIDTH,
            "reads": sum(r["reads"] for r in boots),
            "carts": len(boots[-1]["carts"]),
            "allowed": 40 if trial["campaign"] == "A" else 48,
            "received": len(boots[-1]["visible"]),
            "recorded_before_replay": len(boots[1]["inbox"]),
            "elapsed_ms": boots[-1]["end"] - trial["start"],
        }
    require(tuple(r["phase"] for r in logs["controls"]) == CONTROLS)
    require(logs["updated"] >= trials[-1]["logs"][-1]["end"])
    require(logs["controls"][0]["at"] < trials[4]["sale"] + AGE)
    for row in logs["controls"]:
        grade(trials[4], row, logs["updated"])
        summary[row["phase"]] = {
            "received": len(row["inbox"]),
            "dropped": row["result"]["counts"]["dropped"],
        }
    return {"hashes": hashes(), "logs": logs, "summary": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--measure", type=Path, metavar="NODE_MODULES")
    parser.add_argument(
        "--write", action="store_true", help="replace the measured synthetic record"
    )
    args = parser.parse_args()
    if args.local:
        print(encode(local()))
        return
    if args.measure:
        data = report(measure(args.measure))
        if args.write:
            REPORT.write_text(encode(data) + "\n")
    else:
        require(not args.write)
        data = json.loads(REPORT.read_bytes())
        require(data == report(data["logs"]))
    print(json.dumps(data["summary"], indent=2))


if __name__ == "__main__":
    main()

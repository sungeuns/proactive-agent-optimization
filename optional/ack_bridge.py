"""Local Node-RED acknowledgements, process death, discarded replies and retry costs."""

import argparse
import hashlib
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/ack-bridge.json"
METHODS = ("early", "file", "commit")
ROOT = Path("/tmp/lab")
BATCH = 6
NORMAL = 24
clock = time.monotonic_ns


def require(ok):
    if not ok:
        raise ValueError("Unexpected isolated receipt trace")


def line(obj):
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode()


def event(epoch, index):
    ready = epoch + index
    msg = {
        "origin": "https://offerwatch.invalid",
        "product": [11, "LEAD-B"],
        "ready": ready,
        "expires": ready + 59000,
    }
    if index % 2 == 0:
        msg["total"] = 100000
    return line(msg)


def ack(payload):
    return line({"ack": hashlib.sha256(payload).hexdigest()})


def wait(predicate):
    deadline = time.monotonic() + 5
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError("No isolated receiver progress")
        time.sleep(0.002)


def stored(folder):
    if folder.name == "commit":
        with closing(sqlite3.connect(folder / "inbox.db")) as connection:
            return [
                body.encode() + b"\n"
                for (body,) in connection.execute(
                    "SELECT body FROM inbox ORDER BY rowid"
                )
            ]
    return (folder / "inbox.jsonl").read_bytes().splitlines(keepends=True)


@contextmanager
def receiver(folder, boot):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(12)
        cmd = [
            "/lab/node",
            "--disable-warning=ExperimentalWarning",
            "/lab/ack.cjs",
            folder.name,
            str(server.getsockname()[1]),
            boot,
        ]
        with subprocess.Popen(cmd, cwd=folder, stdout=sys.stderr) as red:
            try:
                conn, addr = server.accept()
                with conn:
                    require(addr[0] == "127.0.0.1")
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    conn.settimeout(3)
                    yield conn
            finally:
                if boot == "repaired":
                    red.terminate()
                else:
                    red.kill()
                red.wait(timeout=4)
            require(red.returncode == (0 if boot == "repaired" else -signal.SIGKILL))


def trial(method, epoch):
    folder = ROOT / method
    folder.mkdir(mode=0o700)
    (folder / "directory").mkdir()
    marks = folder / "marks"
    marks.touch()
    (folder / "inbox.jsonl").touch()
    source = [event(epoch, i) for i in range(NORMAL + 3 * BATCH + 1)]
    reverse = {r: i for i, r in enumerate(source)}
    replies = {ack(r): i for i, r in enumerate(source)}
    phases = {}
    captures = {}
    started = clock()

    def snapshot(label):
        captures[label] = [reverse[r] for r in stored(folder)]

    def transmit(conn, phase, ids, *, pause=False, failure=False, drop=False):
        ids = list(ids)
        if not ids:
            return []
        raw = b"".join(source[i] for i in ids)
        if pause:
            (folder / "pause").touch()
        t = clock()
        conn.sendall(raw)
        if pause:
            wait(lambda: marks.read_text().count("queued") == len(ids))
        if failure:
            wait(lambda: "error" in marks.read_text())
        received = []
        data = b""
        if pause or failure:
            conn.settimeout(0.20)
        while len(received) < len(ids):
            try:
                buf = conn.recv(8192)
            except TimeoutError:
                if pause or failure:
                    break
                raise
            when = clock()
            require(buf)
            data += buf
            while b"\n" in data:
                packet, data = data.split(b"\n", 1)
                index = replies[packet + b"\n"]
                require(index in ids and index not in [i for i, _ in received])
                received.append([index, when - t])
        require(not data)
        phases[phase] = {
            "sent": ids,
            "ack": received,
            "drop": drop,
            "ns": t - started,
            "bytes": len(raw),
            "reply_bytes": sum(len(ack(source[i])) for i, _ in received),
        }
        accepted = set() if drop else {i for i, _ in received}
        return [i for i in ids if i not in accepted]

    queued = range(NORMAL, NORMAL + BATCH)
    lost = range(NORMAL + BATCH, NORMAL + 2 * BATCH)
    confirmed = range(NORMAL + 2 * BATCH, NORMAL + 3 * BATCH)
    with receiver(folder, "first") as conn:
        for i in range(NORMAL):
            transmit(conn, f"live-{i}", [i])
        wait(lambda: len(stored(folder)) == NORMAL)
        retry = transmit(conn, "blocked_before_write", queued, pause=True)
    snapshot("before_write")
    (folder / "pause").unlink()
    with receiver(folder, "retry") as conn:
        transmit(conn, "retry_before_write", retry)
        pending = transmit(conn, "discard_replies", lost, drop=True)
        wait(lambda: all(source[i] in stored(folder) for i in lost))
    snapshot("no_reply")
    with receiver(folder, "resume") as conn:
        transmit(conn, "retry_no_reply", pending)
        wait(
            lambda: (
                len(stored(folder))
                == len(captures["no_reply"]) + (0 if method == "commit" else BATCH)
            )
        )
        transmit(conn, "kill_after_reply", confirmed)
    snapshot("after_reply")
    with receiver(folder, "blocked") as conn:
        failed = transmit(conn, "write_error", [len(source) - 1], failure=True)
    snapshot("write_error")
    with receiver(folder, "repaired") as conn:
        transmit(conn, "retry_error", failed)
        if failed:
            wait(lambda: source[-1] in stored(folder))
    snapshot("final")
    result = {
        "epoch": epoch,
        "phases": phases,
        "stored": captures,
        "marks": marks.read_text().splitlines(),
        "duration_ns": clock() - started,
    }
    return result


def local():
    require(
        os.getcwd() == "/tmp/lab"
        and __file__ == "/lab/ack.py"
        and os.environ["HOME"] == "/tmp/home"
    )
    epoch = time.time_ns() // 1_000_000 - 500
    trials = {k: trial(k, epoch) for k in METHODS}
    return {
        "end_ms": time.time_ns() // 1_000_000,
        "trials": trials,
        "node": subprocess.check_output(["/lab/node", "--version"]).decode().strip(),
        "red": "5.0.12",
    }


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
        (Path(__file__).resolve(), "/lab/ack.py"),
        (Path(__file__).resolve().with_suffix(".cjs"), "/lab/ack.cjs"),
    ]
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
    for src, dest in binds:
        command.extend(["--ro-bind", src, dest])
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
            "LANG",
            "C.UTF-8",
            "--setenv",
            "NODE_RED_DISABLE_TELEMETRY",
            "true",
            "--",
            "/usr/bin/python3",
            "-IB",
            "/lab/ack.py",
            "--local",
        ]
    )
    return json.loads(
        subprocess.check_output(command, env={}, stdin=subprocess.DEVNULL, timeout=110)
    )


def grade(method, trial):
    """Recompute accepted keys, retry attempts, byte costs and rows after each stop."""
    epoch = trial["epoch"]
    source = [event(epoch, i) for i in range(NORMAL + 3 * BATCH + 1)]
    all_ids = set(range(len(source)))
    stages = trial["phases"]
    expected = [f"live-{i}" for i in range(NORMAL)]
    queued = list(range(NORMAL, NORMAL + BATCH))
    dropped = list(range(NORMAL + BATCH, NORMAL + 2 * BATCH))
    after = list(range(NORMAL + 2 * BATCH, NORMAL + 3 * BATCH))
    broken = [len(source) - 1]
    recovered = [] if method == "early" else queued
    repair = broken if method == "commit" else []
    order = {name: [i] for i, name in enumerate(expected)}
    order.update(
        blocked_before_write=queued,
        retry_before_write=recovered,
        discard_replies=dropped,
        retry_no_reply=dropped,
        kill_after_reply=after,
        write_error=broken,
        retry_error=repair,
    )
    require(set(stages) == {k for k, v in order.items() if v})
    counts = Counter(unique=len(source))
    accepted = []
    times = []
    last = 0
    for phase, ids in order.items():
        if not ids:
            continue
        p = stages[phase]
        require(p["sent"] == ids and p["drop"] == (phase == "discard_replies"))
        require(p["ns"] >= last)
        delays = [ns for i, ns in p["ack"]]
        require(delays == sorted(delays) and all(d > 0 for d in delays))
        last = p["ns"] + max(delays, default=0)
        got = [i for i, ns in p["ack"]]
        pending = (
            recovered
            if phase == "blocked_before_write"
            else repair
            if phase == "write_error"
            else []
        )
        require(sorted(got + pending) == ids)
        if phase.startswith("live-") and phase != "live-0":
            times.extend(delays)
        if not p["drop"]:
            accepted.extend(got)
        require(p["bytes"] == sum(len(source[i]) for i in ids))
        require(p["reply_bytes"] == sum(len(ack(source[i])) for i in got))
        counts.update(
            sent=len(ids),
            replies=len(got),
            payload_bytes=p["bytes"],
            reply_bytes=p["reply_bytes"],
            discarded=len(got) if p["drop"] else 0,
        )
    require(last <= trial["duration_ns"])
    require(sorted(accepted) == sorted(all_ids))
    reason = "attempt to write a readonly database" if method == "commit" else "EISDIR"
    require(trial["marks"] == ["queued"] * BATCH + ["error:" + reason])
    snaps = trial["stored"]
    before = list(range(NORMAL))
    require(snaps["before_write"] == before)
    require(snaps["no_reply"] == before + recovered + dropped)
    repeated = [] if method == "commit" else dropped
    base = snaps["no_reply"] + repeated
    actual = snaps["after_reply"][len(base) :]
    require(snaps["after_reply"] == base + actual and actual == after[: len(actual)])
    require(snaps["write_error"] == snaps["after_reply"])
    final = snaps["final"]
    require(final == snaps["write_error"] + repair)
    missing = all_ids - set(final)
    counts.update(
        retries=counts["sent"] - len(source),
        accepted=len(accepted),
        rows=len(final),
        distinct=len(set(final)),
        extra_rows=len(final) - len(set(final)),
        acknowledged_missing=len(missing),
        missing_queued=len(missing.intersection(queued)),
        missing_after_reply=len(missing.intersection(after)),
        missing_write_error=len(missing.intersection(broken)),
    )
    return counts, times


def report(runs):
    require(len(runs) == 3)
    scores = {}
    for method in METHODS:
        total = Counter()
        times = []
        for run in runs:
            require(run["red"] == "5.0.12" and set(run["trials"]) == set(METHODS))
            require(len({r["epoch"] for r in run["trials"].values()}) == 1)
            arm = run["trials"][method]
            require(arm["epoch"] < run["end_ms"] < arm["epoch"] + 59000)
            counts, delays = grade(method, arm)
            total.update(counts)
            times.extend(delays)
        times.sort()
        scores[method] = dict(total) | {
            "normal_rtt_ms": {
                "lines": len(times),
                **{
                    str(percent): round(
                        times[(len(times) * percent + 99) // 100 - 1] / 1e6, 3
                    )
                    for percent in (50, 95, 100)
                },
            }
        }
    return {"runs": runs, "summary": scores}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--measure", type=Path, metavar="NODE_MODULES")
    args = parser.parse_args()
    if args.local:
        print(json.dumps(local()))
        return
    if args.measure:
        result = report([measure(args.measure) for _ in range(3)])
        REPORT.write_bytes(line(result))
    else:
        result = json.loads(REPORT.read_bytes())
        require(result == report(result["runs"]))
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()

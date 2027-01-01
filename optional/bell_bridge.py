"""Local Node-RED TCP In -> Append File -> GNU tail -> another process's stdin."""

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/bell-bridge.json"
LOG = Path("/tmp/lab/events.jsonl")
ORIGIN = "https://offerwatch.invalid"
clock = time.monotonic_ns


def require(condition):
    if not condition:
        raise ValueError("Unexpected local bridge observation")


def wire(obj, *, escaped=False):
    return (
        json.dumps(obj, ensure_ascii=escaped, separators=(",", ":")) + "\n"
    ).encode()


def event(ready, price=True, sku="LEAD-B"):
    obj = {
        "origin": ORIGIN,
        "product": [11, sku],
        "ready": ready,
        "expires": ready + 59000,
    }
    if price:
        obj["total"] = 100000
    return obj


def digest(raw):
    return hashlib.sha256(raw).hexdigest()[:24]


def wait(condition):
    deadline = time.monotonic() + 6
    while not condition():
        if time.monotonic() >= deadline:
            raise TimeoutError("Timed out waiting for isolated pipe")
        time.sleep(0.003)


def consume():
    for raw in sys.stdin.buffer:
        when = clock()
        row = [when, digest(raw)]
        try:
            row.append(json.loads(raw))
        except ValueError:
            row.append(None)
        row.append(len(raw))
        print(json.dumps(row, ensure_ascii=False), flush=True)


class Follower:
    def __init__(self, label, *args):
        self.label = label
        self.args = args
        self.path = Path(label + ".trace")

    def rows(self):
        return [
            json.loads(line)
            for line in self.path.read_bytes().splitlines(keepends=True)
            if line.endswith(b"\n")
        ]

    @contextmanager
    def run(self):
        with (
            self.path.open("wb") as out,
            subprocess.Popen(
                ["/usr/bin/gnutail", *self.args, "-f", LOG], stdout=subprocess.PIPE
            ) as tail,
        ):
            try:
                with subprocess.Popen(
                    [sys.executable, "-IB", __file__, "--receive"],
                    stdin=tail.stdout,
                    stdout=out,
                ) as receiver:
                    tail.stdout.close()
                    try:
                        yield self
                    finally:
                        tail.terminate()
                        tail.wait(timeout=3)
                        require(receiver.wait(timeout=3) == 0)
            finally:
                if tail.poll() is None:
                    tail.terminate()


def scenario(conn):
    sent = []
    epoch = time.time_ns() // 1_000_000 - 5000
    start = clock()

    def emit(phase, batch, *, split=None):
        raw = b"".join(batch)
        stamp = clock()
        conn.sendall(raw[:split])
        if split is not None:
            time.sleep(0.120)
            conn.sendall(raw[split:])
        sent.extend([[phase, stamp, digest(line), len(line)] for line in batch])

    with Follower("online", "-n", "+1").run() as online:
        emit("warm", [wire(event(epoch))])
        wait(lambda: len(online.rows()) == 1)
        for i in range(1, 25):
            line = wire(event(epoch + i, i % 2 == 0))
            emit("paced", [line])
            time.sleep(0.025)
        burst = []
        for i in range(25, 153):
            line = wire(event(epoch + i, i % 2 == 0))
            burst.append(line)
            if i % 4 == 0:
                burst.append(line)
        emit("burst", burst)
        wait(lambda: len(online.rows()) == len(sent))
    # Simulate a checkpoint made only after the last complete consumed line.
    ack = sum(n for *_, n in online.rows())
    require(LOG.stat().st_size == ack)
    emit("offline", [wire(event(epoch + i, i % 2 == 0)) for i in range(153, 159)])
    wait(lambda: LOG.stat().st_size == sum(n for *_, n in sent))
    before_resume = clock()
    with ExitStack() as stack:
        live = stack.enter_context(Follower("new_only", "-n", "0").run())
        replay = stack.enter_context(Follower("all", "-n", "+1").run())
        resume = stack.enter_context(Follower("resume", "-c", f"+{ack + 1}").run())
        wait(lambda: len(resume.rows()) == 6 and len(replay.rows()) == len(sent))
        time.sleep(0.1)
        emit("again", [wire(event(epoch + i, i % 2 == 0)) for i in range(159, 167)])
        wait(
            lambda: (
                len(live.rows()) == 8
                and len(replay.rows()) == len(sent)
                and len(resume.rows()) == 14
            )
        )
        # Transport probes only. These SKUs are outside the bell's reference case.
        utf = wire(event(epoch + 167, sku="실험-B"))
        emit("whole", [utf])
        wait(lambda: len(live.rows()) == 9)
        emit("split", [utf], split=utf.index("실".encode()) + 1)
        escaped = wire(event(epoch + 167, sku="실험-B"), escaped=True)
        emit("escaped", [escaped], split=escaped.index(b"\\u") + 3)
        emit("incomplete", [b'{"origin":"https://offerwatch.invalid",'])
        conn.shutdown(socket.SHUT_WR)
        wait(
            lambda: (
                len(live.rows()) == 12
                and len(replay.rows()) == len(sent)
                and len(resume.rows()) == 18
            )
        )
    return {
        "epoch": epoch,
        "start": start,
        "resume": before_resume,
        "ack": ack,
        "sent": sent,
        "stdin": {
            x.label: [[stamp, h] for stamp, h, _, _ in x.rows()]
            for x in (online, live, replay, resume)
        },
        "probes": [row[2] for row in live.rows()[-4:]],
        "tail": subprocess.check_output(["/usr/bin/gnutail", "--version"])
        .decode()
        .splitlines()[0],
        "node": subprocess.check_output(["/lab/node", "--version"]).decode().strip(),
        "red": "5.0.12",
    }


def local():
    require(
        os.getcwd() == "/tmp/lab"
        and __file__ == "/lab/bridge.py"
        and os.environ["HOME"] == "/tmp/home"
    )
    LOG.touch(mode=0o600, exist_ok=False)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(15)
        with subprocess.Popen(
            ["/lab/node", "/lab/bridge.cjs", str(listener.getsockname()[1])],
            stdout=sys.stderr,
        ) as red:
            try:
                conn, address = listener.accept()
                require(address[0] == "127.0.0.1")
                with conn:
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    result = scenario(conn)
            finally:
                red.terminate()
                try:
                    red.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    red.kill()
                    red.wait()
            require(red.returncode == 0)
    return result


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
        (Path(__file__).resolve(), "/lab/bridge.py"),
        (Path(__file__).resolve().with_suffix(".cjs"), "/lab/bridge.cjs"),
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
            "/lab/bridge.py",
            "--local",
        ]
    )
    return json.loads(
        subprocess.check_output(command, env={}, stdin=subprocess.DEVNULL, timeout=45)
    )


def check_run(c):
    require(c["red"] == "5.0.12" and c["tail"] == "tail (GNU coreutils) 9.7")
    sent = c["sent"]
    rx = c["stdin"]
    phases = (
        ["warm"]
        + ["paced"] * 24
        + ["burst"] * 160
        + ["offline"] * 6
        + ["again"] * 8
        + ["whole", "split", "escaped", "incomplete"]
    )
    require([r[0] for r in sent] == phases)
    require(
        c["start"] <= sent[0][1]
        and c["resume"] > sent[190][1]
        and c["resume"] < sent[191][1]
    )
    require([r[1] for r in sent] == sorted(r[1] for r in sent))
    epoch = c["epoch"]
    normal = []
    for i in range(167):
        line = wire(event(epoch + i, i % 2 == 0))
        normal.extend([line] * (2 if 25 <= i <= 152 and i % 4 == 0 else 1))
    probe = event(epoch + 167, sku="실험-B")
    incomplete = b'{"origin":"https://offerwatch.invalid",'
    raw = normal + [wire(probe), wire(probe), wire(probe, escaped=True), incomplete]
    require([r[2:] for r in sent] == [[digest(b), len(b)] for b in raw])
    require(c["ack"] == sum(map(len, normal[:185])))
    full, split, escaped, bad = c["probes"]
    require(full == escaped == probe and bad is None)
    require(split == event(epoch + 167, sku="\ufffd\ufffd\ufffd험-B"))
    output = normal + [
        wire(full),
        wire(split),
        wire(escaped, escaped=True),
        incomplete + b"\n",
    ]
    windows = {
        "online": (0, 185),
        "new_only": (191, 203),
        "all": (0, 203),
        "resume": (185, 203),
    }
    require(rx.keys() == windows.keys())
    for label, (a, b) in windows.items():
        rows = rx[label]
        require([h for t, h in rows] == [digest(r) for r in output[a:b]])
        require([t for t, h in rows] == sorted(t for t, h in rows))
        for (t, _), (_, s, _, _) in zip(rows, sent[a:b], strict=True):
            require(
                t >= s and (t < c["resume"] if label == "online" else t >= c["resume"])
            )
    elapsed = {}
    for label, a, b in (
        ("warm", 0, 1),
        ("paced", 1, 25),
        ("burst", 25, 185),
        ("offline", 185, 191),
        ("again", 191, 199),
    ):
        rows = rx["online"] + rx["resume"]
        elapsed[label] = [rows[i][0] - sent[i][1] for i in range(a, b)]
    pending = Counter(r[2] for r in sent[185:199])
    restart = {}
    for option in ("new_only", "all", "resume"):
        got = Counter(h for t, h in rx[option][:-4])
        restart[option] = {
            "missed": (pending - got).total(),
            "extra": (got - pending).total(),
            "received": got.total(),
        }
    return elapsed, restart


def report(runs):
    require(len(runs) == 3 and len({r["epoch"] for r in runs}) == len(runs))
    elapsed = {}
    restarts = []
    for run in runs:
        times, counts = check_run(run)
        for name, samples in times.items():
            elapsed.setdefault(name, []).extend(samples)
        restarts.append(counts)
    require(restarts[0] == restarts[1] == restarts[2])
    latency = {}
    for name, samples in elapsed.items():
        ordered = sorted(samples)
        n = len(ordered)
        latency[name] = {"lines": n} | {
            k: round(ordered[(n * p + 99) // 100 - 1] / 1e6, 3)
            for k, p in (("p50", 50), ("p95", 95), ("max", 100))
        }
    return {"runs": runs, "latency_ms": latency, "restart_per_run": restarts[0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--receive", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--measure", type=Path, metavar="NODE_MODULES")
    args = parser.parse_args()
    if args.local:
        print(json.dumps(local()))
        return
    if args.receive:
        consume()
        return
    if args.measure:
        data = report([measure(args.measure) for _ in range(3)])
        REPORT.write_bytes(wire(data))
    else:
        data = json.loads(REPORT.read_bytes())
        require(data == report(data["runs"]))
    print(json.dumps({k: v for k, v in data.items() if k != "runs"}, indent=2))


if __name__ == "__main__":
    main()

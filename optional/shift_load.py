"""Local-only atomic replacement benchmark. Durable evidence uses the final view."""

import argparse
import contextlib
import hashlib
import itertools
import json
import math
import os
import platform
import select
import statistics
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from tools.shift_watch import Watch

CLOCK = time.monotonic_ns
MS = 1_000_000
ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/shift-load.json"
MODES = ("separate", "shared", "stat", "watch", "batch")
EXTRA = ("stat80", "batch40")
FAST = REPORT.with_name("shift-load-fast.json")
COUNT = 32
SETS = (4, 32)
ROUNDS = 3
EPOCHS = (("start", 250), ("quiet", 750), ("spaced", 1650), ("burst", 2150))
REOPEN = (("reopen", 500),)


def check(test):
    if not test:
        raise ValueError("Invalid Shift benchmark")


def publish(folder, k, rev):
    temp = folder / "draft"
    packet = {
        "format": "offerwatch-shift-1",
        "origin": "https://offerwatch.invalid",
        "product": k,
        "sku": "LAMP-" + str(k),
        "revision": rev,
        "saved_ms": time.time_ns() // MS,
        "start": int(time.time()) + 3600 + rev,
    }
    with os.fdopen(
        os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
    ) as f:
        f.write(json.dumps(packet, separators=(",", ":")).encode())
    # Start the timer immediately before rename. A racing reader cannot predate it.
    at = CLOCK()
    os.replace(temp, folder / (str(k) + ".json"))
    return at


def read(path, k):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        s = os.fstat(f.fileno())
        check(s.st_uid == os.getuid() and (s.st_mode & 0o777) == 0o600)
        o = json.loads(f.read(1024))
    check(o["product"] == k and o["sku"] == "LAMP-" + str(k))
    return o["revision"]


def pause(stamp):
    while CLOCK() < stamp:
        time.sleep(max(0, (stamp - CLOCK()) / 1e9))


def worker(mode, folder, targets, write, go, epochs):
    def send(*args):
        line = (" ".join(map(str, args)) + "\n").encode()
        check(os.write(write, line) == len(line))

    tracker = mode in ("watch", "batch", "batch40")
    send("ready")
    t0 = int(os.read(go, 32))
    pause(t0)
    base = time.process_time_ns()
    paths = {k: folder / (str(k) + ".json") for k in targets}
    stamps, last = {}, {}
    tick = t0
    changed = None
    with Watch(folder) if tracker else contextlib.nullcontext() as watcher:
        if watcher:
            check(watcher.native)
        for phase, end_ms in epochs:
            end = t0 + end_ms * MS
            reads = stats = 0
            while CLOCK() < end:
                if tracker or CLOCK() >= tick:
                    todo = paths if changed is None else paths.keys() & changed
                    for k in todo:
                        if mode in ("stat", "stat80"):
                            stats += 1
                            s = paths[k].stat()
                            marker = (s.st_ino, s.st_size, s.st_ctime_ns, s.st_mtime_ns)
                            if stamps.get(k) == marker:
                                continue
                            stamps[k] = marker
                        rev = read(paths[k], k)
                        reads += 1
                        if rev != last.get(k):
                            last[k] = rev
                            for client in targets[k]:
                                send("update", k, rev, client)
                    if not tracker:
                        tick += (80 if mode == "stat80" else 250) * MS
                if tracker:
                    changed = watcher.wait(max(0, (end - CLOCK()) / 1e9))
                    if changed and mode in ("batch", "batch40"):
                        # Delay once; drain other IDs until a single, fixed deadline.
                        cutoff = min(
                            CLOCK() + (40 if mode == "batch40" else 10) * MS, end
                        )
                        while CLOCK() < cutoff:
                            more = watcher.wait(max(0, (cutoff - CLOCK()) / 1e9))
                            if more is None:
                                changed = None
                                break
                            changed.update(more)
                else:
                    pause(min(tick, end))
            cpu = time.process_time_ns()
            send("stats", phase, reads, stats, cpu - base)
            base = cpu


def run(mode, n):
    clients = {k: list(range(k - 1, COUNT, n)) for k in range(1, n + 1)}
    assignments = (
        [{1 + i % n: [i]} for i in range(COUNT)] if mode == "separate" else [clients]
    )
    sends = {}
    receipts = defaultdict(dict)
    costs = defaultdict(lambda: [0, 0, 0, 0])
    shifts = {}
    epochs = {}
    with tempfile.TemporaryDirectory() as d:
        directory = Path(d)
        revs = defaultdict(int)

        def push(key, phase):
            revs[key] += 1
            k = (key, revs[key])
            sends[k] = (phase, publish(directory, *k))

        def receive(line, at):
            tag, *data = line.split()
            if tag == "stats":
                cost = costs[data[0]]
                for i, v in enumerate(data[1:] + ["1"]):
                    cost[i] += int(v)
            elif tag == "update":
                key, r, client = map(int, data)
                versions = receipts[(key, r)]
                check(client in clients[key] and client not in versions)
                versions[client] = at
            else:
                check(False)

        def cycle(windows, plan):
            r, w = os.pipe()
            kids = {}
            for group in assignments:
                go, begin = os.pipe()
                pid = os.fork()
                if not pid:
                    try:
                        os.close(r)
                        os.close(begin)
                        worker(mode, directory, group, w, go, windows)
                    except (OSError, ValueError, TypeError, RuntimeError):
                        import traceback

                        traceback.print_exc()
                        os._exit(1)
                    os._exit(0)
                os.close(go)
                kids[pid] = begin
            os.close(w)
            pipe = os.fdopen(r, "rb", buffering=0)
            for _ in kids:
                check(pipe.readline() == b"ready\n")
            origin = CLOCK() + 30 * MS
            epochs[windows[0][0]] = origin
            for fd in kids.values():
                os.write(fd, str(origin).encode())
                os.close(fd)
            for ms, k, phase in plan + [(windows[-1][1] + 50, 0, None)]:
                target = origin + ms * MS
                while CLOCK() < target:
                    if not select.select([r], [], [], max(0, (target - CLOCK()) / 1e9))[
                        0
                    ]:
                        break
                    block = os.read(r, 65536)
                    at = CLOCK()
                    if not block:
                        break
                    check(block.endswith(b"\n"))
                    for line in block.decode().splitlines():
                        receive(line, at)
                if k:
                    push(k, phase)
                    shifts.setdefault(phase, []).append((CLOCK() - target) // 1000)
            for line in pipe:
                receive(line.decode(), CLOCK())
            pipe.close()
            for pid in kids:
                check(os.waitpid(pid, 0) == (pid, 0))

        for k in clients:
            push(k, "start")
        plan = [(790, 1, "spaced"), (1100, 2, "spaced"), (1410, 1, "spaced")]
        # 128 updates over 64 ms. One or more slots may be merged by design.
        plan.extend((1700 + i / 2, 1 + i % n, "burst") for i in range(128))
        cycle(EPOCHS, plan)
        for _ in range(3):
            for k in clients:
                push(k, "reopen")
        time.sleep(0.08)
        cycle(REOPEN, [])
    check(receipts.keys() <= sends.keys())
    records = []
    for (k, r), (phase, at) in sends.items():
        start = max(at, epochs.get(phase, at))
        delays = [(v - start) // 1000 for v in receipts[k, r].values()]
        records.append([phase, k, r, (at - epochs["start"]) // 1000, sorted(delays)])
    return {
        "n": n,
        "mode": mode,
        "workers": len(assignments),
        "costs": dict(costs),
        "restart_us": (epochs["reopen"] - epochs["start"]) // 1000,
        "events": records,
        "slip_us": {k: max(v) for k, v in shifts.items()},
    }


def measure(modes=MODES):
    rows = []
    for i in range(ROUNDS):
        for n in SETS if i % 2 == 0 else SETS[::-1]:
            for m in modes[i:] + modes[:i]:
                row = run(m, n)
                rows.append(row)
                print(i, n, m, row["costs"], flush=True)
    return {
        "os": platform.system(),
        "python": platform.python_version(),
        "watch": hashlib.sha256(
            (ROOT / "tools/shift_watch.py").read_bytes()
        ).hexdigest(),
        "runs": rows,
    }


def p95(seq):
    return sorted(seq)[math.ceil(0.95 * len(seq)) - 1] if seq else None


def verify(data, modes=MODES):
    """Replay event groups and compute facts from stored microsecond observations."""
    check(data["os"] == "Linux")
    check(
        data["watch"]
        == hashlib.sha256((ROOT / "tools/shift_watch.py").read_bytes()).hexdigest()
    )
    order = [
        (n, m)
        for i in range(ROUNDS)
        for n in (SETS if i % 2 == 0 else SETS[::-1])
        for m in modes[i:] + modes[:i]
    ]
    check(len(order) == len(data["runs"]))
    groups = defaultdict(list)
    for (n, m), row in zip(order, data["runs"], strict=True):
        check((row["n"], row["mode"]) == (n, m))
        check(row["workers"] == (COUNT if m == "separate" else 1))
        check(set(row["costs"]) == {p for p, _ in EPOCHS + REOPEN})
        listeners = COUNT // n
        events = row["events"]
        expected = (
            [("start", k) for k in range(1, n + 1)]
            + [("spaced", k) for k in (1, 2, 1)]
            + [("burst", 1 + i % n) for i in range(128)]
            + [("reopen", k) for _ in range(3) for k in range(1, n + 1)]
        )
        check([(e[0], e[1]) for e in events] == expected)
        check(set(row["slip_us"]) == {"spaced", "burst"})
        check(
            all(
                type(x) in (int, float) and x >= 0 and int(x) == x
                for x in row["slip_us"].values()
            )
        )
        counts = defaultdict(int)
        reads = stats = cpu = 0
        for phase, (r, s, c, kids) in row["costs"].items():
            check(all(type(x) is int and x >= 0 for x in (r, s, c)) and c > 0)
            check(kids == row["workers"] and (m in ("stat", "stat80") or not s))
            check(
                phase not in ("start", "reopen")
                or r >= (COUNT if m == "separate" else n)
            )
            if phase == "quiet" and m in ("watch", "batch", "batch40"):
                check(r == 0)
            if m in ("stat", "stat80"):
                check(s >= r)
            reads += r
            stats += s
            cpu += c
        check(all(a[3] <= b[3] for a, b in itertools.pairwise(events)))
        check(row["restart_us"] > events[-1][3])
        rec = defaultdict(list)
        for i, (phase, k, rev, at, delays) in enumerate(events):
            counts[k] += 1
            check(rev == counts[k])
            check(
                type(at) is int
                and len(delays) <= listeners
                and delays == sorted(delays)
            )
            check(all(type(d) is int and d >= 0 for d in delays))
            if phase == "start":
                check(at <= 0)
                rec["initial"].extend(delays)
            elif phase == "reopen":
                if i < len(events) - n:
                    check(not delays)
                else:
                    rec["resume"].extend(delays)
                    rec["outage"].extend([row["restart_us"] - at + x for x in delays])
            elif phase == "spaced":
                rec["spaced"].extend(delays)
            else:
                rec["sent"].extend(delays)
                if i >= n + 3 + 128 - n:
                    rec["burst"].extend(delays)
        check(len(rec["sent"]) <= 128 * listeners)
        check(len(rec["initial"]) == COUNT)
        entry = {
            "reads": reads,
            "stats": stats,
            "cpu_ms": round(cpu / 1e6, 3),
            "active_cpu_ms": round(
                (
                    row["costs"]["burst"][2]
                    + row["costs"]["quiet"][2]
                    + row["costs"]["spaced"][2]
                )
                / 1e6,
                3,
            ),
            "quiet_reads": row["costs"]["quiet"][0],
            "quiet_ms": round(row["costs"]["quiet"][2] / 1e6, 3),
            "burst_reads": row["costs"]["burst"][0],
            "sent": len(rec["sent"]),
            "spaced_reads": row["costs"]["spaced"][0],
        }
        for key, target in (
            ("initial", COUNT),
            ("spaced", listeners * 3),
            ("burst", COUNT),
            ("resume", COUNT),
            ("outage", COUNT),
        ):
            check(len(rec[key]) <= target)
            entry[key] = {
                "target": target,
                "received": len(rec[key]),
                "by_100ms": sum(d <= 100000 for d in rec[key]),
                "p95_us": p95(rec[key]),
            }
        groups[f"{n}/{m}"].append(entry)
    summary = {}
    for key, rows in groups.items():
        values = {}
        for k, v in rows[0].items():
            if isinstance(v, dict):
                values[k] = {
                    metric: (
                        statistics.median(q[k][metric] for q in rows)
                        if all(q[k][metric] is not None for q in rows)
                        else None
                    )
                    if metric == "p95_us"
                    else sum(q[k][metric] for q in rows)
                    for metric in v
                }
            else:
                values[k] = statistics.median(q[k] for q in rows)
        summary[key] = values
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--fast", action="store_true")
    args = cli.parse_args()
    modes, path = (EXTRA, FAST) if args.fast else (MODES, REPORT)
    if args.measure:
        data = measure(modes)
        verify(data, modes)
        path.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(json.dumps(verify(json.loads(path.read_bytes()), modes), indent=1))

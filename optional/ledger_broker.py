"""A disconnected MQTT 5 trial for the first public sale below a private price limit."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/ledger-broker.json"
TOPIC = "offerwatch/demo/lot/"
N = 100
CUTS = (5, 10, 20, 30, 40)
MODES = (
    "latest",
    "last",
    "cheapest",
    "history",
    "suffix",
    "session",
    "aged",
    "expired",
)
CASES = ("mx", "flat", "rising", "dense", "steps")
CHECKS = ("latest", "last", "cheapest", "history", "suffix")


def require(ok):
    if not ok:
        raise ValueError("Unexpected offline ledger observation")


def suffix(rows):
    stack = []
    for opened, minimum in rows:
        while stack and stack[-1][1] >= minimum:
            stack.pop()
        stack.append([opened, minimum])
    return stack


def compressed(rows, mode):
    if mode == "tail3":
        return rows[-3:]
    if mode == "last":
        return rows[-1:]
    if mode == "cheapest" and rows:
        return [min(rows, key=lambda r: (r[1], -r[0]))]
    if mode == "history":
        return rows
    if mode in ("suffix", "expired"):
        return suffix(rows)
    return []


def frames(trace):
    # Input is a chronological list of [time, unit], zero marks a regular price.
    closed = []
    current = None
    prev = 0
    for n, (at, unit) in enumerate(trace, 1):
        require(at > prev and unit >= 0)
        prev = at
        if not unit:
            require(current)
            closed.append(current)
            current = None
        elif not current:
            current = [at, unit]
        else:
            current = [current[0], min(current[1], unit)]
        row = {"seq": n, "opened": current[0] if current else 0, "unit": unit}
        yield row, closed.copy()


def packet(row, closed, mode):
    if mode not in ("session", "aged", "latest"):
        row = row | {"past": compressed(closed, mode)}
    return json.dumps(row, separators=(",", ":")).encode()


def choose(opened, unit, past, join, cap):
    return (
        opened > join
        and 0 < unit <= cap
        and not any(at > join and low <= cap for at, low in past)
    )


def evaluate(data, mode, expected, join, cap):
    """Only the most recent current offer may trigger a new check."""
    if not data or data[-1]["seq"] != expected:
        return False
    last = data[-1]
    if mode in ("session", "aged"):
        seen = {}
        for r in data[:-1]:
            if r["opened"]:
                key = r["opened"]
                seen[key] = min(r["unit"], seen.get(key, r["unit"]))
        past = seen.items()
    else:
        past = last.get("past", ())
    return choose(last["opened"], last["unit"], past, join, cap)


def panel(history):
    from optional import resend_history as mx

    table, stamps = mx.read_steam(history)
    stats = Counter(apps=len(table), records=sum(stamps.values()), eligible=0)
    sample = []
    for app, path in table.items():
        base = path[0][2]
        if not all(0 < price and ref == base for _, price, ref in path):
            continue
        starts = [i for i in range(1, len(path)) if path[i - 1][1] == base > path[i][1]]
        if len(starts) < 2:
            continue
        stats["eligible"] += 1
        stats["more_than_two"] += len(starts) > 2
        trace = [
            [t, u if u < base else 0] for t, u, _ in path[starts[0] : starts[-1] + 1]
        ]
        last, closed = list(frames(trace))[-1]
        require(len(closed) == len(starts) - 1)
        stats["same_price"] += closed[-1][1] == last["unit"]
        stats["past"] += len(closed)
        stats["kept"] += len(suffix(closed))
        for offset in ("early", "late"):
            join = trace[0][0] - 1 if offset == "early" else closed[-1][0] + 1
            for pct in CUTS:
                cap = base * (100 - pct) // 100
                if cap < last["unit"]:
                    continue
                stats[offset + "_under"] += 1
                correct = choose(last["opened"], last["unit"], closed, join, cap)
                stats[offset + "_valid"] += correct
                for mode in CHECKS:
                    predicted = choose(
                        last["opened"],
                        last["unit"],
                        compressed(closed, mode),
                        join,
                        cap,
                    )
                    stats[offset + "_" + mode + "_wrong"] += predicted != correct
        rank = hashlib.sha256(("ledger-broker-1/" + app).encode()).digest()
        sample.append((rank, [base, trace]))
    require(len(sample) >= 10)
    return {"digest": mx.STEAM, "counts": stats}, [
        trace for _, trace in sorted(sample)[:10]
    ]


def stress(case):
    # The most recent prior interval is not evidence about the prior 31.
    rows = []
    for i in range(32):
        at = 1800000000 + i * 100
        low = 70000 if case in ("flat", "dense") else 62000 + i * 1000
        if case == "steps":
            low = 62000 if i < 8 else 75000 if i < 16 else 95000
        rows.extend([[at, low], [at + 50, 0]])
    rows.append([1800003200, 60000])
    return [[100000, rows] for _ in range(1 if case in ("dense", "steps") else 10)]


def assignments(sample):
    out = []
    for topic, (base, trace) in enumerate(sample):
        last, closed = list(frames(trace))[-1]
        pivot = 7 if len(closed) == 32 and (topic >= 5 or len(sample) == 1) else -1
        for join in (trace[0][0] - 1, closed[pivot][0] + 1):
            for pct in CUTS:
                cap = base * (100 - pct) // 100
                target = choose(last["opened"], last["unit"], closed, join, cap)
                out.append((join, cap, target))
    if len(sample) == 1:
        out = out * 10
    require(len(out) == N)
    return out


def send(source, topic, body, retain, ttl):
    from mqtt_lab import mqtt

    properties = mqtt.Properties(mqtt.PacketTypes.PUBLISH)
    if ttl:
        properties.MessageExpiryInterval = 1
    tx = source.client.publish(topic, body, qos=1, retain=retain, properties=properties)
    tx.wait_for_publish(timeout=4)
    require(tx.is_published() and source.pub[-1] in (0, 16))


def run(mode, sample):
    from mqtt_lab import Link, broker

    saved = mode in ("session", "aged")
    rules = assignments(sample)
    published = [
        [packet(row, closed, mode) for row, closed in frames(trace)]
        for _, trace in sample
    ]
    readers = [[] for _ in range(N)]

    def connect(i):
        session = ("return" if readers[i] else "save") if saved else "clean"
        readers[i].append(
            Link(
                site,
                f"device{i:03d}",
                TOPIC + str(i * len(sample) // N),
                session=session,
            )
        )

    def close(i):
        if readers[i] and not readers[i][-1].finished.is_set():
            readers[i][-1].close()

    with (
        broker() as site,
        Link(site, "source00", seller=True) as publisher,
        ThreadPoolExecutor(max_workers=10) as pool,
    ):
        try:
            list(pool.map(connect, range(N)))
            list(pool.map(close, range(N)))
            for i, packets in enumerate(published):
                for body in packets[:-1]:
                    send(publisher, TOPIC + str(i), body, not saved, mode == "aged")
            if mode == "aged":
                time.sleep(2.25)
            for i, packets in enumerate(published):
                send(
                    publisher, TOPIC + str(i), packets[-1], not saved, mode == "expired"
                )
            if mode == "expired":
                time.sleep(2.25)
            list(pool.map(connect, range(N)))
            time.sleep(0.5)
            checkpoint = sum(len(pair[-1].messages) for pair in readers)
            if mode == "session":
                expected = sum(map(len, published)) * (N // len(sample))
                end = time.monotonic() + 8
                while (
                    sum(len(pair[-1].messages) for pair in readers) < expected
                    and time.monotonic() < end
                ):
                    time.sleep(0.02)
                time.sleep(0.1)
        finally:
            list(pool.map(close, range(N)))
    evidence = []
    for i, (before, after) in enumerate(readers):
        require(not before.messages)
        rx = []
        packets = published[i * len(sample) // N]
        for _, channel, body, ret, qos in after.messages:
            r = json.loads(body)
            require(
                qos == 1
                and channel == TOPIC + str(i * len(sample) // N)
                and body == packets[r["seq"] - 1]
            )
            require(ret == int(not saved))
            rx.append(r)
        expected = (
            list(range(1, len(packets) + 1))
            if mode == "session"
            else ([] if mode == "expired" else [len(packets)])
        )
        require([r["seq"] for r in rx] == expected)
        elapsed = after.messages[-1][0] - after.start if after.messages else None
        join, cap, truth = rules[i]
        output = evaluate(rx, mode, len(packets), join, cap)
        evidence.append(
            [
                len(rx),
                sum(sum(link.stats()[3:5]) for link in (before, after)),
                int(after.resumed),
                int(truth),
                int(output),
                elapsed,
            ]
        )
    print(mode, sum(r[0] for r in evidence), file=sys.stderr, flush=True)
    return {
        "checkpoint": checkpoint,
        "sizes": [list(map(len, p)) for p in published],
        "acks": len(publisher.pub),
        "source": sum(publisher.stats()[3:5]),
        "receivers": evidence,
    }


def local():
    require(
        __file__ == "/lab/ledger.py"
        and os.getcwd() == "/tmp/lab"
        and os.environ["HOME"] == "/tmp/home"
    )
    sys.path[:0] = ["/lab", "/lab/usr/lib/python3/dist-packages"]
    import paho.mqtt

    samples = json.load(sys.stdin)
    result = {
        "broker": subprocess.check_output(["mosquitto", "-h"]).decode().splitlines()[0],
        "paho": paho.mqtt.__version__,
        "cases": {},
    }
    for name in CASES:
        modes = MODES if name == "mx" else CHECKS + ("session", "tail3")
        result["cases"][name] = {mode: run(mode, samples[name]) for mode in modes}
    print(json.dumps(result, separators=(",", ":")))


def measure(usr, history):
    counts, mx = panel(history)
    samples = {case: mx if case == "mx" else stress(case) for case in CASES}
    usr = usr.resolve(strict=True)
    require((usr / "sbin/mosquitto").is_file())
    bindings = [
        ("/usr", "/usr"),
        (usr, "/lab/usr"),
        (Path(__file__).resolve(), "/lab/ledger.py"),
        (ROOT / "optional/mqtt_lab.py", "/lab/mqtt_lab.py"),
        (ROOT / "tools/mqtt_watch.py", "/lab/tools/mqtt_watch.py"),
    ]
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
    for a, b in bindings:
        cmd.extend(["--ro-bind", a, b])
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
            "/lab/usr/sbin:/lab/usr/bin:/usr/bin",
            "--setenv",
            "LD_LIBRARY_PATH",
            "/lab/usr/lib/x86_64-linux-gnu",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--",
            "/usr/bin/python3",
            "-IB",
            "/lab/ledger.py",
            "--local",
        ]
    )
    result = json.loads(
        subprocess.check_output(
            cmd, env={}, input=json.dumps(samples).encode(), timeout=165
        )
    )

    return result | {"source": counts}


def summarize(mode, record):
    sizes = record["sizes"]
    devices = record["receivers"]
    count = len(sizes)
    require(count in (1, 10) and len(devices) == N)
    require(record["acks"] == sum(map(len, sizes)))
    sent = sum(sum(seq) for seq in sizes)
    require(0 < sent < record["source"])
    delivered = payload_bytes = traffic = 0
    outcomes = Counter()
    elapsed = []
    for i, (n, wire, resume, target, decision, delay) in enumerate(devices):
        frames = sizes[i * count // N]
        expected = len(frames) if mode == "session" else int(mode != "expired")
        require(n == expected and resume == int(mode in ("session", "aged")))
        require(target in (0, 1) and decision in (0, 1))
        body = sum(frames[-n:]) if n else 0
        require(wire > body)
        if n:
            require(type(delay) is int and delay >= 0)
            elapsed.append(delay)
        else:
            require(delay is None and not decision)
        delivered += n
        payload_bytes += body
        traffic += wire
        outcomes[target, decision] += 1
    require(0 <= record["checkpoint"] <= delivered)
    delays = sorted(elapsed)
    return {
        "published": record["acks"],
        "received": delivered,
        "payload_bytes": sent + payload_bytes,
        "source_bytes": record["source"],
        "wire_bytes": record["source"] + traffic,
        "truth": outcomes[1, 0] + outcomes[1, 1],
        "correct": outcomes[1, 1],
        "wrong": outcomes[0, 1],
        "missed": outcomes[1, 0],
        "after_checkpoint": delivered - record["checkpoint"],
        "p95_ms": delays[94] if delays else None,
    }


def validate(data):
    from optional import resend_history as mx

    require(
        data["broker"].startswith("mosquitto version 2.0.22")
        and data["paho"] == "2.1.0"
    )
    require(data["source"]["digest"] == mx.STEAM)
    counts = data["source"]["counts"]
    require(counts["apps"] >= counts["eligible"] >= counts["more_than_two"])
    require(counts["eligible"] <= counts["kept"] <= counts["past"])
    for offset in ("early", "late"):
        valid = counts[offset + "_valid"]
        under = counts[offset + "_under"]
        require(0 <= valid <= under <= counts["eligible"] * len(CUTS))
        require(counts[offset + "_latest_wrong"] == under - valid)
        require(
            counts[offset + "_history_wrong"] == counts[offset + "_suffix_wrong"] == 0
        )
    require(set(data["cases"]) == set(CASES))
    results = {}
    for case, methods in data["cases"].items():
        require(
            set(methods)
            == set(MODES if case == "mx" else CHECKS + ("session", "tail3"))
        )
        answer = results[case] = {}
        reference = [v[3] for v in methods["history"]["receivers"]]
        for mode, record in methods.items():
            require([v[3] for v in record["receivers"]] == reference)
            require(
                list(map(len, record["sizes"]))
                == list(map(len, methods["history"]["sizes"]))
            )
            summary = answer[mode] = summarize(mode, record)
            if mode in ("history", "suffix", "session"):
                require(not summary["wrong"] and not summary["missed"])
            if case != "mx":
                sample = stress(case)
                assignments_expected = assignments(sample)
                for i, (join, cap, truth) in enumerate(assignments_expected):
                    path = sample[i * len(sample) // N][1]
                    packets = [
                        packet(row, closed, mode) for row, closed in frames(path)
                    ]
                    require(
                        [len(b) for b in packets]
                        == record["sizes"][i * len(sample) // N]
                    )
                    rx = packets if mode == "session" else packets[-1:]
                    got = evaluate(
                        [json.loads(b) for b in rx], mode, len(packets), join, cap
                    )
                    require(record["receivers"][i][3:5] == [int(truth), int(got)])
        require(answer["suffix"]["payload_bytes"] <= answer["history"]["payload_bytes"])
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", nargs=2, type=Path, metavar=("USR", "HISTORY_ZIP"))
    parser.add_argument(
        "--replay",
        type=Path,
        help="Check the original MX archive against the aggregate",
    )
    args = parser.parse_args()
    data = measure(*args.measure) if args.measure else json.loads(REPORT.read_bytes())
    results = validate(data)
    if args.replay:
        counts, sample = panel(args.replay)
        require(data["source"] == counts)
        for mode, record in data["cases"]["mx"].items():
            for i, (join, cap, target) in enumerate(assignments(sample)):
                tx = [
                    packet(row, closed, mode)
                    for row, closed in frames(sample[i // 10][1])
                ]
                require(record["sizes"][i // 10] == list(map(len, tx)))
                rx = tx if mode == "session" else [] if mode == "expired" else tx[-1:]
                predicted = evaluate(
                    [json.loads(b) for b in rx], mode, len(tx), join, cap
                )
                require(record["receivers"][i][3:5] == [int(target), int(predicted)])
    if args.measure:
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    for case, rows in results.items():
        for mode, record in rows.items():
            print(case, mode, *record.values())


if __name__ == "__main__":
    if sys.argv[1:] == ["--local"]:
        local()
    else:
        main()

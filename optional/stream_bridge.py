"""Measure fan-out and missing public price transitions across MQTT reconnects."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/stream-bridge.json"
MODES = ("live", "shared", "latest", "session", "pair", "change", "peak", "four")
AMOUNTS = (100000, 102200, 100000, 100000, 99999)
TOPIC = "offerwatch/demo/LEAD-B"
DEVICES = 100
STAGES = range(1, 6)


def require(ok):
    if not ok:
        raise ValueError("Unexpected stream bridge observation")


def revisions(mode, n, amounts=AMOUNTS):
    if mode == "peak" and n > 1:
        previous = max(range(max(1, n - 3), n), key=lambda i: (amounts[i - 1], i))
        return [previous, n]
    width = {"pair": 2, "four": 4}.get(mode, 1)
    if mode == "change":
        for i in range(n - 1, 0, -1):
            if amounts[i - 1] != amounts[n - 1]:
                return [i, n]
    return list(range(max(1, n - width + 1), n + 1))


def payload(mode, n):
    data = []
    for i in revisions(mode, n):
        t = 1800000000000 + i * 10000
        data.append(
            {
                "origin": "https://offerwatch.invalid",
                "product": [11, "LEAD-B"],
                "ready": t,
                "expires": t + 10000,
                "total": AMOUNTS[i - 1],
            }
        )
    msg = {"events": data} if mode in ("pair", "change", "peak", "four") else data[0]
    return json.dumps(msg, separators=(",", ":")).encode()


def run(mode):
    from mqtt_lab import Link, broker

    topic = "$share/watch/" + TOPIC if mode == "shared" else TOPIC
    keep = mode not in ("session", "live")
    saved = mode == "session"
    raw = {payload(mode, n): n for n in STAGES}
    links = [[] for _ in range(DEVICES)]
    codes = []
    step = 0
    with (
        broker() as site,
        Link(site, "source00", seller=True) as pub,
        ThreadPoolExecutor(max_workers=10) as pool,
    ):

        def connect(i):
            session = ("return" if links[i] else "save") if saved else "clean"
            link = Link(site, f"reader{i:03d}", topic, session=session, ms=lambda: step)
            links[i].append(link)

        def disconnect(i):
            if links[i] and not links[i][-1].finished.is_set():
                links[i][-1].close()

        try:
            list(pool.map(connect, range(DEVICES)))
            for step in STAGES:
                codes.append(pub.send(TOPIC, payload(mode, step), keep))
                if step > 1:
                    list(pool.map(connect, range((step - 1) * 20, step * 20)))
                time.sleep(0.25)
                if step == 1:
                    list(pool.map(disconnect, range(20, DEVICES)))
        finally:
            list(pool.map(disconnect, range(DEVICES)))
    records = []
    for history in links:
        obs = []
        wire = []
        for link in history:
            wire.append(link.stats()[3:])
            for stage, name, body, ret, qos in link.messages:
                require(name == TOPIC and qos == 1 and body in raw)
                obs.append([stage, raw[body], ret])
        records.append({"wire": wire, "rx": obs})
    print(mode, sum(len(r["rx"]) for r in records), file=sys.stderr, flush=True)
    return {"pub": pub.stats()[3:5], "codes": codes, "devices": records}


def local():
    require(
        __file__ == "/lab/stream.py"
        and os.getcwd() == "/tmp/lab"
        and os.environ["HOME"] == "/tmp/home"
    )
    sys.path[:0] = ["/lab", "/lab/usr/lib/python3/dist-packages"]
    import paho.mqtt

    mos = subprocess.check_output(["mosquitto", "-h"]).decode().splitlines()[0]
    return {
        "broker": mos,
        "paho": paho.mqtt.__version__,
        "arms": {mode: run(mode) for mode in MODES},
    }


def measure(usr):
    usr = usr.resolve(strict=True)
    require((usr / "sbin/mosquitto").is_file())
    bindings = [
        ("/usr", "/usr"),
        (usr, "/lab/usr"),
        (Path(__file__).resolve(), "/lab/stream.py"),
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
            "/lab/stream.py",
            "--local",
        ]
    )
    return json.loads(
        subprocess.check_output(cmd, env={}, stdin=subprocess.DEVNULL, timeout=135)
    )


def classify(mode, rx, amounts=AMOUNTS, cap=100000):
    # Separate public history from observations that could still trigger a current check.
    seen = 0
    first = exit_seen = exit_live = second = False
    under = []
    for phase, n, _ in rx:
        for i in revisions(mode, n, amounts):
            if i <= seen:
                continue
            seen = i
            live = i == phase
            if amounts[i - 1] > cap:
                exit_seen = True
                exit_live |= live
            elif i == 1 and live:
                first = True
            elif live:
                under.append(i)
                if first and exit_seen:
                    second = True
    return {
        "first": first,
        "exit": exit_seen,
        "exit_live": exit_live,
        "restart_price": bool(under),
        "second": second,
        "timely": second and exit_live,
        "duplicate_if_each": max(0, len(under) - 1),
    }


def grade(mode, arm):
    require(arm["codes"] == [0] * 5 and len(arm["devices"]) == DEVICES)
    require(len(arm["pub"]) == 2 and all(type(t) is int and t > 0 for t in arm["pub"]))
    by_revision = [0] * 5
    totals = {
        "seller_bytes": sum(arm["pub"]),
        "payload_bytes": sum(len(payload(mode, n)) for n in STAGES),
        "devices_bytes": 0,
        "resumed": 0,
        "retained": 0,
        "messages": 0,
        "by_group": [0] * 5,
    }
    for i, row in enumerate(arm["devices"]):
        group = i // 20
        require(len(row["wire"]) == 1 + int(bool(group)))
        for visit, (up, down, resume) in enumerate(row["wire"]):
            require(
                up > 0 and down > 0 and resume == int(mode == "session" and visit == 1)
            )
            totals["resumed"] += resume
            totals["devices_bytes"] += up + down
        rx = row["rx"]
        previous = 0
        for stage, n, retain in rx:
            require(previous < n <= stage <= 5)
            require(stage == 1 if n == 1 else stage == max(n, group + 1))
            require(not (n != stage and mode != "session"))
            if mode in ("shared", "live"):
                require(not retain and (n == 1 or n > group + 1))
            else:
                require(
                    retain == int(mode != "session" and group > 0 and n == group + 1)
                )
            previous = n
            by_revision[n - 1] += 1
            totals["retained"] += retain
            totals["messages"] += 1
        scores = classify(mode, rx)
        totals["by_group"][group] += int(scores["second"])
        for key, value in scores.items():
            totals[key] = totals.get(key, 0) + int(value)
    totals["per_revision"] = by_revision
    totals["mqtt_bytes"] = totals["seller_bytes"] + totals["devices_bytes"]
    return totals


def report(data):
    require(data["paho"] == "2.1.0" and data["broker"] == "mosquitto version 2.0.22")
    require(set(data["arms"]) == set(MODES))
    return {
        "capture": data,
        "summary": {mode: grade(mode, data["arms"][mode]) for mode in MODES},
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    cli.add_argument("--measure", type=Path, metavar="USR")
    arg = cli.parse_args()
    if arg.local:
        print(json.dumps(local()))
        return
    if arg.measure:
        data = report(measure(arg.measure))
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    else:
        data = json.loads(REPORT.read_bytes())
        require(data == report(data["capture"]))
    for name, row in data["summary"].items():
        print(name, row)


if __name__ == "__main__":
    main()

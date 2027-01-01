"""Registration with one pre-existing retained MQTT notice. Only --measure needs MQTT."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/measured/lantern-persist-seed.json"
CAPTURE_SHA256 = "969ad4374f80e84fea165b1ba65f6d2a9d68cf571a181e7e027d4625f6a9df6f"
VOLUMES = (0, 1, 2, 8, 30, 512)
MODES = ("resume", "reset")
DEVICES = 2
TOPIC = "offerwatch/demo/1/A13"
FINAL = 100512


def require(ok):
    if not ok:
        raise ValueError("Invalid single campaign MQTT trial")


def offer(revision):
    from tools.mqtt_watch import encode, notice

    amount = {FINAL - 2: 105000, FINAL: 110000}.get(
        revision, 120000 + 100 * (revision % 2)
    )
    return encode(notice(revision, amount, 1800000000000, "A13"))


def observe(n):
    from mqtt_lab import Link, broker

    packets = {offer(i): i for i in range(FINAL - n, FINAL + 1)}
    first, *updates = packets
    readers = {mode: [{} for _ in range(DEVICES)] for mode in MODES}
    with broker() as hub, Link(hub, "provider", seller=True) as source:
        acks = [source.send(TOPIC, first, True)]
        for stage in ("enrol", "return"):
            if stage == "return":
                acks.extend(source.send(TOPIC, body, True) for body in updates)
            for m, mode in enumerate(MODES):
                for i, row in enumerate(readers[mode]):
                    session = (
                        "save"
                        if stage == "enrol"
                        else ("return" if mode == "resume" else "clean")
                    )
                    with Link(hub, f"agent{m}{i}", TOPIC, session=session) as client:
                        limit = time.monotonic() + 6
                        while True:
                            client.signal.clear()
                            if not client.signal.wait(0.2):
                                break
                            require(time.monotonic() < limit)
                    received = []
                    for _, name, body, flag, qos in client.messages:
                        require(name == TOPIC and qos == 1)
                        received.append([packets[body], flag])
                    row[stage] = {"wire": client.stats()[3:], "received": received}

    print(
        n,
        acks[0],
        source.stats()[3:5],
        {
            mode: [stage["wire"] for stage in readers[mode][0].values()]
            for mode in MODES
        },
        file=sys.stderr,
        flush=True,
    )
    return {"n": n, "publisher": source.stats()[3:5], "acks": acks, "readers": readers}


def local():
    require(
        __file__ == "/lab/stream.py"
        and os.getcwd() == "/tmp/lab"
        and os.environ["HOME"] == "/tmp/home"
    )
    sys.path[:0] = ["/lab", "/lab/usr/lib/python3/dist-packages"]
    import paho.mqtt

    return {
        "broker": subprocess.check_output(["mosquitto", "-h"]).decode().splitlines()[0],
        "paho": paho.mqtt.__version__,
        "runs": [observe(n) for n in VOLUMES],
    }


def measure(usr):
    from optional import stream_bridge

    with patch.object(stream_bridge, "__file__", __file__):
        return stream_bridge.measure(usr)


def grade(run, n):
    require(run["n"] == n and run["acks"] == [16] + [0] * n)
    require(run["publisher"] == [177 + 105 * n, 16 + 4 * n])
    require(set(run["readers"]) == set(MODES))
    require(
        all(len(offer(i)) + len(TOPIC) + 7 == 105 for i in range(FINAL - n, FINAL + 1))
    )
    publisher = sum(run["publisher"])
    per_reader = {}
    total = {}
    for mode, clients in run["readers"].items():
        require(len(clients) == DEVICES)
        resume = mode == "resume"
        wire = [71 + 4 * n, 11 + 105 * n, 1] if resume else [104, 122, 0]
        rows = (
            [[i, 0] for i in range(FINAL - n + 1, FINAL + 1)]
            if resume
            else [[FINAL, 1]]
        )
        byte_counts = []
        for c in clients:
            require(c["enrol"] == {"wire": [104, 122, 0], "received": [[FINAL - n, 1]]})
            require(c["return"] == {"wire": wire, "received": rows})
            byte_counts.append(
                sum(sum(c[stage]["wire"][:2]) for stage in ("enrol", "return"))
            )
        per_reader[mode] = byte_counts[0]
        total[mode] = publisher + sum(byte_counts)
    return {
        "updates": n,
        "publisher": publisher,
        "devices_per_mode": DEVICES,
        "per_reader": per_reader,
        "publisher_plus_readers": total,
    }


def report(capture):
    require(
        capture["broker"] == "mosquitto version 2.0.22" and capture["paho"] == "2.1.0"
    )
    require(len(capture["runs"]) == len(VOLUMES))
    return {
        "capture": capture,
        "summary": [
            grade(run, n) for run, n in zip(capture["runs"], VOLUMES, strict=True)
        ],
    }


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def verify(data):
    require(
        hashlib.sha256(encode(data["capture"]).encode()).hexdigest() == CAPTURE_SHA256
    )
    require(encode(data) == encode(report(data["capture"])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--measure", type=Path, metavar="USR")
    args = parser.parse_args()
    if args.local:
        print(json.dumps(local()))
    elif args.measure:
        print(encode(report(measure(args.measure))))
    else:
        verify(json.loads(REPORT.read_bytes()))
        print(f"Verified {len(VOLUMES)} pre-seeded MQTT trials")

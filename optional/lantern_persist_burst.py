"""One campaign, different offline update volumes. Only --measure needs MQTT."""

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
REPORT = ROOT / "results/measured/lantern-persist-burst.json"
CAPTURE_SHA256 = "075c9fcd78b6d61b270293580e8c220b85472b79779824bd910208a56584337d"
VOLUMES = (1, 8, 32, 128, 256, 512)
CASES = tuple((n, 4) for n in VOLUMES + (29, 30, 312, 313)) + ((512, 9), (512, 10))
MODES = ("resume", "reset", "fresh")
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


def observe(n, devices):
    from mqtt_lab import Link, broker

    packets = {offer(i): i for i in range(FINAL - n + 1, FINAL + 1)}
    readers = {mode: [] for mode in MODES}
    with broker() as hub, Link(hub, "provider", seller=True) as source:
        for m, mode in enumerate(MODES):
            for i in range(devices):
                row = {"wire": [], "revisions": [], "retained": 0}
                if mode != "fresh":
                    with Link(hub, f"agent{m}{i}", TOPIC, session="save") as client:
                        require(not client.messages)
                    row["wire"].append(client.stats()[3:])
                readers[mode].append(row)
        acks = [source.send(TOPIC, body, True) for body in packets]
        for m, mode in enumerate(MODES):
            for i, row in enumerate(readers[mode]):
                session = "return" if mode == "resume" else "clean"
                with Link(hub, f"agent{m}{i}", TOPIC, session=session) as client:
                    pending = time.monotonic() + 6
                    while True:
                        client.signal.clear()
                        if not client.signal.wait(0.2):
                            break
                        require(time.monotonic() < pending)
                row["wire"].append(client.stats()[3:])
                for _, name, body, flag, qos in client.messages:
                    require(name == TOPIC and qos == 1)
                    row["revisions"].append(packets[body])
                    row["retained"] += flag

    print(
        n,
        {mode: readers[mode][0]["wire"] for mode in MODES},
        source.stats()[3:5],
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
        "runs": [observe(n, devices) for n, devices in CASES],
    }


def measure(usr):
    from optional import stream_bridge

    with patch.object(stream_bridge, "__file__", __file__):
        return stream_bridge.measure(usr)


def threshold(source, full, retained, factor):
    margin = full - factor * retained
    if margin <= 0:
        return None
    return ((factor - 1) * source + margin - 1) // margin


def grade(run, n, devices):
    require(run["n"] == n and run["acks"] == [0] * n)
    require(set(run["readers"]) == set(MODES))
    revisions = list(range(FINAL - n + 1, FINAL + 1))
    # Frame lengths hold for the fixed-width notices, topic, credentials and IDs.
    require({len(offer(i)) + len(TOPIC) + 7 for i in revisions} == {105})
    require(run["publisher"] == [72 + 105 * n, 11 + 4 * n])
    source = sum(run["publisher"])
    per_reader = {}
    for mode, records in run["readers"].items():
        require(len(records) == devices)
        for row in records:
            history = mode == "resume"
            require(row["revisions"] == (revisions if history else [FINAL]))
            require(row["retained"] == int(not history))
            wire = [] if mode == "fresh" else [[100, 17, 0]]
            wire.append([71 + 4 * n, 11 + 105 * n, 1] if history else [104, 122, 0])
            require(row["wire"] == wire)
        per_reader[mode] = sum(a + b for a, b, _ in records[0]["wire"])
    total = {
        mode: source + sum(a + b for row in records for a, b, _ in row["wire"])
        for mode, records in run["readers"].items()
    }
    return {
        "updates": n,
        "devices_per_mode": devices,
        "publisher": source,
        "per_reader": per_reader,
        "publisher_plus_readers": total,
        "minimum_devices_model": {
            str(factor): threshold(
                source, per_reader["resume"], per_reader["reset"], factor
            )
            for factor in (10, 100)
        },
    }


def report(capture):
    require(
        capture["broker"] == "mosquitto version 2.0.22" and capture["paho"] == "2.1.0"
    )
    require(len(capture["runs"]) == len(CASES))
    summary = [
        grade(row, n, devices)
        for row, (n, devices) in zip(capture["runs"], CASES, strict=True)
    ]
    return {"capture": capture, "summary": summary}


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def verify(data):
    require(
        hashlib.sha256(encode(data["capture"]).encode()).hexdigest() == CAPTURE_SHA256
    )
    require(encode(report(data["capture"])) == encode(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", type=Path, metavar="USR")
    parser.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.local:
        print(json.dumps(local()))
    elif args.measure:
        print(encode(report(measure(args.measure))))
    else:
        saved = json.loads(REPORT.read_bytes())
        verify(saved)
        print(f"Verified {len(CASES)} single-topic broker trials")

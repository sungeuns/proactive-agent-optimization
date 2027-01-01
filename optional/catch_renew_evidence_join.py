#!/usr/bin/env python3
"""Offline FCM pilot. Run with fcm.csv map.csv evidence.json or --self-test."""

import csv
import io
import json
import re
import sys
from pathlib import Path

LIMIT = 4 * 1024 * 1024
KEY = ["project_number", "app_name", "sdk_platform", "message_id", "instance_id"]
EVENTS = ("MESSAGE_ACCEPTED", "MESSAGE_DELIVERED")
ERROR = "Invalid pilot input. No result.\n"


def require(ok):
    if not ok:
        raise ValueError


def code(value):
    return isinstance(value, str) and re.fullmatch("[A-Z0-9]{8,24}", value)


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def array(value, size):
    require(isinstance(value, list) and len(value) == size)
    return value


def blank_transport(document):
    """Validate the entire evidence template before attaching any receipts."""
    version, run, rows = array(document, 3)
    require(integer(version, 1, 1) and code(run))
    require(isinstance(rows, list) and 1 <= len(rows) <= 2000)
    targets = {}
    for row in rows:
        unit, cart, error, frames, transport = array(row, 5)
        require(code(unit) and unit not in targets and transport == [])
        require(integer(error, 0, 500) and isinstance(frames, list))
        if cart is not None and cart is not False:
            require(isinstance(cart, list) and cart[2:] in ([], ["DEVICE"]))
            time, total = array(cart[:2], 2)
            require(integer(time, 0, 3_600_000) and integer(total, 1, 10**9))
        previous = -1001
        for frame in frames:
            time, amount = array(frame, 2)
            require(integer(time, previous + 1, 3_602_000))
            require(amount is None or integer(amount, -1, 10**9))
            previous = time
        targets[unit] = transport
    return run, targets


def records(text, header):
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    require(next(reader, None) == header)
    for row in reader:
        require(len(row) == len(header))
        yield row


def scoped_key(fields):
    project, app, platform, message, instance = fields
    require(re.fullmatch("[1-9][0-9]{0,18}", project) and int(project) < 2**63)
    require(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+", app))
    require(platform == "ANDROID")
    for value in (message, instance):
        # No trimming, parsing, case folding or fallback to a shorter key.
        require(re.fullmatch(r"[!#-~]{1,512}", value))
    return tuple(fields)


def join(fcm, mapping, evidence):
    """Convert three bounded UTF-8 byte strings to a validated evidence file."""
    require(max(map(len, (fcm, mapping, evidence))) <= LIMIT)
    require(b"\\" not in evidence)  # Literal ASCII codes, as required by the scorer.
    document = json.loads(evidence.decode("utf-8"))
    run, targets = blank_transport(document)
    lookup = {}
    attempts = set()
    raw_ids = set()
    for row in records(mapping.decode("utf-8"), ["run", "id", "attempt", *KEY]):
        batch, unit, attempt = row[:3]
        key = scoped_key(row[3:])
        require(batch == run and unit in targets and code(attempt))
        require(key not in lookup and attempt not in attempts)
        raw_ids.update(key[3:])
        lookup[key] = unit, attempt
        attempts.add(attempt)
    require(raw_ids.isdisjoint({run, *targets, *attempts}))

    observed = set()
    for row in records(fcm.decode("utf-8"), [*KEY, "event"]):
        key = scoped_key(row[:-1])
        event = row[-1]
        require(key in lookup and event in EVENTS)
        unit, attempt = lookup[key]
        observed.add((unit, attempt, event))
    for unit, attempt, event in sorted(observed):
        targets[unit].append([attempt, event])
    result = (json.dumps(document, separators=(",", ":")) + "\n").encode("ascii")
    require(len(result) <= LIMIT)
    return result


def read_file(name):
    path = Path(name)
    require(path.is_file())
    with path.open("rb") as source:
        data = source.read(LIMIT + 1)
    require(len(data) <= LIMIT)
    return data


def self_test():
    header = b"project_number,app_name,sdk_platform,message_id,instance_id"
    first = b"112233,com.test.one,ANDROID,0:abc,install-x"
    other = b"112233,com.test.two,ANDROID,0:abc,install-x"
    mapping = (
        b"run,id,attempt,"
        + header
        + b"\n"
        + b"PILOT001,UNIT0001,SEND0001,"
        + first
        + b"\n"
        + b"PILOT001,UNIT0002,SEND0002,"
        + other
        + b"\n"
    )
    events = header + b",event\n" + (first + b",MESSAGE_DELIVERED\n") * 2
    template = b'[1,"PILOT001",[["UNIT0001",null,0,[],[]],["UNIT0002",false,0,[],[]]]]'
    expected = json.loads(template)
    expected[2][0][4] = [["SEND0001", "MESSAGE_DELIVERED"]]
    require(json.loads(join(events, mapping, template)) == expected)
    for invalid in (
        mapping.replace(first, other),
        mapping.replace(first, first + b"y"),
    ):
        try:
            join(events, invalid, template)
        except ValueError:
            continue
        raise ValueError


def main(args):
    try:
        if args == ["--self-test"]:
            self_test()
            print("ok")
        else:
            require(len(args) == 3)
            output = join(*(read_file(name) for name in args))
            sys.stdout.buffer.write(output)
    except (ValueError, OSError, csv.Error, RecursionError, MemoryError):
        # Do not echo identifiers, paths, malformed CSV contents or tracebacks.
        sys.stderr.write(ERROR)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

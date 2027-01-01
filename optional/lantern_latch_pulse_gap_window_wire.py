"""Synthetic price-window receipts over fresh HTTP/1.1 loopback connections."""

import argparse
import hashlib
import json
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_packet as packet
from .lantern_latch_pulse_relay_host import canonical

STEM = "lantern-latch-pulse-gap-window-wire"
ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "3963ba6ab75a8b2af4b3f3967f28d7fb765b2984ed6dc6dfc08159716169e46d"
PIN = "168e9610e3494a2421a7379638c3727cc551970502c238848f00a57809f90d22"
SIZES = (1, 10, 100, 500)
BASE = 1800000000000
LOOP = "127.0.0.1"
REQUEST = b"GET /public HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
CLOCK = ("publish", "encoded", "send", "received", "parsed", "decision")
now = time.monotonic_ns


def stale(age_us):
    """Require positive slack after setup, display and guard at a five-second horizon."""
    return age_us + (500 + 3500 + 130) * 1000 >= 5000000


def body(n, at):
    prices = [
        {
            "item": f"SKU{i:04d}",
            "prior_total": 102000,
            "changes": [
                [BASE - 9000000, 99000],
                [BASE - 2400000, 102000],
                [BASE - 500, 99000],
            ],
            "total_krw": 99000,
            "firm_until_ms": at + 5000,
        }
        for i in range(n)
    ]
    return json.dumps(
        {"published_ms": at, "prices": prices}, separators=(",", ":")
    ).encode("ascii")


def header(n):
    return f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {n}\r\nConnection: close\r\n\r\n".encode(
        "ascii"
    )


def select(doc, n, cap=100000):
    require(set(doc) == {"published_ms", "prices"} and len(doc["prices"]) == n)
    published = doc["published_ms"]
    origins = []
    for i, row in enumerate(doc["prices"]):
        require(
            set(row) == {"item", "prior_total", "changes", "total_krw", "firm_until_ms"}
        )
        require(
            row["item"] == f"SKU{i:04d}" and row["firm_until_ms"] == published + 5000
        )
        previous = row["prior_total"]
        last = start = 0
        for stamp, price in row["changes"]:
            require(0 < last + 1 <= stamp <= published and price > 0)
            if previous > cap >= price:
                start = stamp
            last, previous = stamp, price
        require(previous == row["total_krw"])
        if start and previous <= cap:
            origins.append((row["item"], start))
    return origins


def serve(listener, epoch, n, hold):
    client, peer = listener.accept()
    with client:
        require(peer[0] == LOOP)
        client.settimeout(4)
        stream = bytearray()
        while len(stream) < len(REQUEST):
            data = client.recv(4096)
            require(data)
            stream.extend(data)
        require(stream == REQUEST)
        publish = now()
        at = BASE + (publish - epoch) // 1000000
        raw = body(n, at)
        prefix = header(len(raw))
        encoded = now()
        if hold:
            time.sleep(0.9)
        send = now()
        client.sendall(prefix + raw)
    return publish, encoded, send, at


def request(listener, pool, epoch, n, hold):
    pending = pool.submit(serve, listener, epoch, n, hold)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        client.settimeout(4)
        start = now()
        client.connect(listener.getsockname())
        client.sendall(REQUEST)
        data = bytearray()
        while chunk := client.recv(65536):
            data.extend(chunk)
            require(len(data) < 200000)
        received = now()
    top, sep, payload = bytes(data).partition(b"\r\n\r\n")
    require(top + sep == header(len(payload)))
    doc = json.loads(payload, object_pairs_hook=unique)
    parsed = now()
    ids = select(doc, n)
    decision = now()
    publish, encoded, send, at = pending.result()
    require(
        doc["published_ms"] == at
        and len(ids) == n
        and all(t == BASE - 500 for _, t in ids)
    )
    stamps = (publish, encoded, send, received, parsed, decision)
    row = {k: (t - start) // 1000 for k, t in zip(CLOCK, stamps, strict=True)}
    row["age_us"] = (decision - publish) // 1000
    row["refresh"] = stale(row["age_us"])
    row["body"] = len(payload)
    row["headers"] = len(top) + 4
    return row, ids


def settings():
    return [(n, i >= 8) for i in range(10) for n in SIZES]


def totals(doc, n=500, hold=False):
    group = [r for r in doc["rows"] if r["size"] == n and r["hold"] == hold]
    first = [r["first"] for r in group]
    retry = [r["retry"] for r in group if r["retry"] is not None]

    def span(values):
        return [min(values), max(values)] if values else []

    return {
        "size": n,
        "hold": hold,
        "n": len(group),
        "body": first[0]["body"],
        "request_headers": len(REQUEST),
        "response_headers": first[0]["headers"],
        "age_us": span([r["age_us"] for r in first]),
        "end_to_end_us": span([r["decision"] for r in first]),
        "parse_validate_us": span([r["decision"] - r["received"] for r in first]),
        "over500": sum(r["age_us"] >= 500000 for r in first),
        "refresh": len(retry),
        "retry_age_us": span([r["age_us"] for r in retry]),
        "held": sum(r["refresh"] for r in retry),
        "exchanges": len(first) + len(retry),
    }


def check(doc):
    require(
        set(doc)
        == {"plan", "reference", "request_headers", "rows", "sent", "may_display"}
    )
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["reference"] == packet.PIN and doc["request_headers"] == len(REQUEST))
    require(doc["sent"] is False and doc["may_display"] is False)
    sizes = {n: len(body(n, BASE)) for n in SIZES}
    for row, (size, hold) in zip(doc["rows"], settings(), strict=True):
        require(
            set(row) == {"size", "hold", "first", "retry"}
            and type(row["size"]) is int
            and row["size"] == size
            and row["hold"] is hold
        )
        require((row["retry"] is not None) is row["first"]["refresh"])
        for rec, slow in ((row["first"], hold), (row["retry"], False)):
            if rec is None:
                continue
            require(set(rec) == set(CLOCK) | {"body", "headers", "age_us", "refresh"})
            require(
                all(type(v) is int and v >= 0 for k, v in rec.items() if k != "refresh")
            )
            times = [rec[k] for k in CLOCK]
            require(times == sorted(times))
            require(
                rec["body"] == sizes[size]
                and rec["headers"] == len(header(sizes[size]))
            )
            require(abs(rec["decision"] - rec["publish"] - rec["age_us"]) <= 1)
            require(rec["refresh"] is stale(rec["age_us"]))
            if slow:
                require(rec["send"] - rec["encoded"] >= 900000)
    return doc


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    rows = []
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener,
        ThreadPoolExecutor(1) as pool,
    ):
        listener.bind((LOOP, 0))
        listener.listen(1)
        listener.settimeout(4)
        epoch = now()
        for n, hold in settings():
            first, ids = request(listener, pool, epoch, n, hold)
            retry = None
            if first["refresh"]:
                retry, new_ids = request(listener, pool, epoch, n, False)
                require(ids == new_ids)
            rows.append({"size": n, "hold": hold, "first": first, "retry": retry})
    return check(
        {
            "plan": PLAN_SHA,
            "reference": packet.PIN,
            "request_headers": len(REQUEST),
            "rows": rows,
            "sent": False,
            "may_display": False,
        }
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        require(not FILE.exists())
        doc = measure()
        with FILE.open("xb") as stream:
            stream.write(canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
    for mode in (False, True):
        for size in SIZES:
            print(totals(doc, size, mode))

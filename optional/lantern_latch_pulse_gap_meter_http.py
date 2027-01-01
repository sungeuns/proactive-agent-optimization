"""Measure HTTP/1.1 octets over two private loopback connections.

The caller and server agree on a revision counter and sorted catalog. This
experiment uses mock offers, a trusted clock and reachable POST receiver.
Only HTTP bytes are counted, not connections, TCP/IP, TLS or real alerts.
"""

import argparse
import gzip
import hashlib
import json
import socket
import zlib
from bisect import bisect_right
from contextlib import contextmanager
from email.utils import formatdate
from itertools import islice

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_meter as meter
from . import lantern_latch_pulse_gap_rhythm_device as device

base, ref, WEEK = meter.base, meter.ref, meter.WEEK
MAIN, EXTRA, YEARS = meter.MAIN, meter.EXTRA, meter.YEARS
STEM = meter.STEM + "-http"
PLAN = ref.source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ref.source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "4a958370b4b112e6a1fe0146dd600115f4e79dc1f6b7918201f1052ae6850822"
PIN = "63b27e9de0360ce63cafca3acd46f4976063c724c19ccabea5c4b5252a73a1a7"
CREDIT = meter.CREDIT | {
    "changes": "First selected 20-station catalog per year. Measured HTTP/1.1 loopback requests, responses and acknowledged POSTs on simulated offers. No external connections or actual notifications."
}
ARMS = (*meter.ARMS, "weekly_html", "packet_html")
FIELDS = (
    "requests",
    "unchanged",
    "get_request_headers",
    "get_response_headers",
    "get_response_body",
    "sent",
    "acks",
    "post_request_headers",
    "post_request_body",
    "post_response_headers",
    "found",
    "within3h",
    "with_hourly",
    "with_three",
)
BINARY = "application/octet-stream"
HTML = "text/html; charset=utf-8"
HOST = "127.0.0.1"


def parse(raw):
    head, sep, body = raw.partition(b"\r\n\r\n")
    require(sep and len(head) <= 4096)
    first, *lines = head.decode("ascii").split("\r\n")
    headers = dict(line.split(": ", 1) for line in lines)
    require(
        len(lines) == len(headers)
        and len(body) == int(headers.get("Content-Length", "0"))
    )
    require(headers.get("Content-Encoding") in (None, "gzip"))
    return first, headers, body


def message(first, headers, body=b"", mime=BINARY):
    lines = [first, *headers]
    if body:
        compressed = zlib.compress(body, level=6, wbits=31)
        if len(compressed) < len(body):
            body = compressed
            lines.append("Content-Encoding: gzip")
        lines.extend((f"Content-Type: {mime}", f"Content-Length: {len(body)}"))
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body


def local(raw):
    """Offline tests use the same parser without opening sockets."""
    return raw


@contextmanager
def connection():
    """One private HTTP/1.1 connection. No listener remains during the trial."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        client.settimeout(5)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind((HOST, 0))
            listener.settimeout(5)
            listener.listen(1)
            client.connect(listener.getsockname())
            server, peer = listener.accept()
        with server:
            require(peer == client.getsockname() and peer[0] == HOST)
            server.settimeout(5)
            with client.makefile("rb") as to_client, server.makefile("rb") as to_server:

                def transfer(raw):
                    # Exactly one outstanding small message in either direction.
                    sender, reader = (
                        (server, to_client)
                        if raw.startswith(b"HTTP/")
                        else (client, to_server)
                    )
                    require(len(raw) < 16384)
                    sender.sendall(raw)
                    size = 0
                    head = bytearray()
                    while True:
                        line = reader.readline(4096)
                        require(line.endswith(b"\r\n") and len(head) < 4096)
                        head.extend(line)
                        if line.startswith(b"Content-Length: "):
                            size = int(line.split(b":")[1])
                        if line == b"\r\n":
                            break
                    require(0 <= size < 16384)
                    received = bytes(head) + reader.read(size)
                    require(received == raw)
                    return received

                yield transfer


def receive(row, key, transmit, raw):
    actual = transmit(raw)
    first, headers, body = parse(actual)
    row[key + "_headers"] += len(actual) - len(body)
    if body:
        require(key in ("get_response", "post_request"))
        row[key + "_body"] += len(body)
        if headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return first, headers, body


def date(at):
    # A deterministic virtual clock. The Date field is always a full HTTP date.
    return "Date: " + formatdate(1735689600 + at, usegmt=True)


def fetch(row, transmit, path, at, cursor, history, through):
    """GET with a shared weak revision tag. Empty suffixes get a bodyless 304."""
    line = f"GET {path}/changes HTTP/1.1"
    request = message(
        line,
        (
            "Host: offers.localhost",
            "Accept-Encoding: gzip",
            f'If-None-Match: W/"{cursor}"',
        ),
    )
    request_line, fields, empty = receive(row, "get_request", transmit, request)
    require(request_line == line and not empty)
    row["requests"] += 1
    tag = f'W/"{through}"'
    common = (
        date(at),
        f"ETag: {tag}",
        "Cache-Control: private, no-cache",
        "Vary: Accept-Encoding",
    )
    if fields["If-None-Match"] == tag:
        response = message("HTTP/1.1 304 Not Modified", common)
    else:
        after = int(fields["If-None-Match"][3:-1])
        require(0 <= after < through <= len(history))
        response = message("HTTP/1.1 200 OK", common, b"".join(history[after:through]))
    status, headers, data = receive(row, "get_response", transmit, response)
    if status == "HTTP/1.1 304 Not Modified":
        row["unchanged"] += 1
        require(not data and headers["ETag"] == f'W/"{cursor}"')
    else:
        require(status == "HTTP/1.1 200 OK" and headers["Content-Type"] == BINARY)
        require(data and len(data) % 16 == 0)
    updated = cursor + len(data) // 16
    require(updated == through and headers["ETag"] == f'W/"{updated}"')
    return updated, data


def unpack(raw):
    require(len(raw) == 16)
    return tuple(
        int.from_bytes(raw[i:j]) for i, j in ((0, 2), (2, 6), (6, 11), (11, 16))
    )


def deliver(row, transmit, path, at, frames, html):
    body = (
        meter.table(unpack(frames[i : i + 16]) for i in range(0, len(frames), 16))
        if html
        else frames
    )
    line = f"POST {path}/drops HTTP/1.1"
    request = message(line, ("Host: device.localhost",), body, HTML if html else BINARY)
    method, headers, data = receive(row, "post_request", transmit, request)
    row["sent"] += 1
    require(method == line and headers["Content-Type"] == (HTML if html else BINARY))
    received = meter.unpack(data) if html else data
    require(received == frames)
    reply = message("HTTP/1.1 204 No Content", (date(at),))
    status, _, empty = receive(row, "post_response", transmit, reply)
    require(status == "HTTP/1.1 204 No Content" and not empty)
    row["acks"] += 1
    return received


def ticks(row, post, path, mode, frames, caps):
    if mode in meter.packet.PERIODIC:
        yield from meter.packet.PERIODIC[mode]
        return
    if mode.startswith("packet"):
        batches = meter.packet.pack(frames, 60)
    else:
        batches = ((int.from_bytes(b[2:6]), b) for b in frames)
    seen = 0
    last = None
    for at, body in batches:
        data = deliver(row, post, path, at, body, mode.endswith("_html"))
        drops = [
            meter.trigger.receive(data[i : i + 16], caps)
            for i in range(0, len(data), 16)
        ]
        if at != last and at < WEEK and seen < 14 and any(cross for _, cross in drops):
            seen += 1
            last = at
            yield at
    yield WEEK


def replay_week(rows, get, post, stations, year, week):
    path = f"/catalog/{year}/{week:02d}"
    start = base.START + week * WEEK
    initial, edits = device.interval(stations, start, start + WEEK)
    times = [e[0] for e in edits]
    history = [meter.frame(int(sku[1:]), t, a, b) for t, sku, a, b in edits]
    frames = [raw for raw, e in zip(history, edits, strict=True) if e[2] > e[3]]
    caps = [v[0] - 20 for _, v in stations]
    quick = {}
    for name in ARMS:
        row = rows[name]
        prices = [initial[f"P{i:02d}"] for i in range(len(caps))]
        cursor = 0
        active, seen = {}, set()
        quick[name] = set()
        for t in ticks(row, post, path, name, frames, caps):
            cursor, data = fetch(
                row, get, path, t, cursor, history, bisect_right(times, t)
            )
            for j in range(0, len(data), 16):
                i, issued, old, new = unpack(data[j : j + 16])
                require(prices[i] == old and issued <= t)
                prices[i] = new
                if old > caps[i] >= new:
                    active[i] = issued
                elif new > caps[i]:
                    active.pop(i, None)
            for event in active.items():
                if event not in seen and t - event[1] <= 10800:
                    quick[name].add(event)
                seen.add(event)
        require(cursor == len(history))
        row["found"] += len(seen)
    for name, matched in quick.items():
        rows[name]["within3h"] += len(matched)
        rows[name]["with_hourly"] += len(matched & quick["hours_1"])
        rows[name]["with_three"] += len(matched & quick["hours_3"])
    for name in ("packet", "weekly"):
        require(quick[name] == quick[name + "_html"])


def panel(year, get, post):
    source = ref.field.histories(year, YEARS[year], dict.fromkeys(ref.field.SUPPORT, 0))
    stations = [
        (
            times,
            meter.packet.rhythm.holdout.normalize(raw) if int(year) <= 2021 else raw,
        )
        for times, raw in islice(source, 20)
    ]
    source.close()
    require(len(stations) == 20)
    rows = {k: dict.fromkeys(FIELDS, 0) for k in ARMS}
    for week in range(4, 24):
        replay_week(rows, get, post, stations, year, week)
    return rows


def totals(doc, selected=MAIN):
    selected = tuple(selected)
    require(
        selected and len(selected) == len(set(selected)) and set(selected) <= set(YEARS)
    )
    prior = meter.totals(meter.read(), selected, sample=True)
    results = {k: prior[k] for k in meter.COUNTS}
    results["arms"] = {}
    for name in ARMS:
        a = {k: sum(doc["panels"][year][name][k] for year in selected) for k in FIELDS}
        a["missed"] = results["episodes"] - a["found"]
        a["late"] = a["found"] - a["within3h"]
        a["to_device"] = (
            a["get_response_headers"]
            + a["get_response_body"]
            + a["post_request_headers"]
            + a["post_request_body"]
        )
        a["to_seller"] = a["get_request_headers"] + a["post_response_headers"]
        a["total"] = a["to_device"] + a["to_seller"]
        results["arms"][name] = a
    return results


def check(doc):
    require(set(doc) == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["credit"] == CREDIT and doc["reference"] == meter.PIN)
    require(doc["panels"].keys() == YEARS.keys())
    previous = meter.read()
    for year, rows in doc["panels"].items():
        require(set(rows) == set(ARMS))
        for name, a in rows.items():
            base.counts(a, FIELDS)
            refrow = previous["panels"][year]["first20"]["arms"][
                name.removesuffix("_html")
            ]
            for k in (
                "requests",
                "unchanged",
                "sent",
                "found",
                "within3h",
                "with_hourly",
                "with_three",
            ):
                require(a[k] == refrow[k])
            require(a["get_response_body"] == refrow["history_bytes"])
            require(
                a["post_request_body"]
                == refrow["html_bytes" if name.endswith("_html") else "binary_bytes"]
            )
            require(a["acks"] == a["sent"])
            require(
                a["post_response_headers"]
                == a["acks"] * len(message("HTTP/1.1 204 No Content", (date(0),)))
            )
            if name.endswith("_html"):
                same = rows[name.removesuffix("_html")]
                require(a["get_request_headers"] == same["get_request_headers"])
                require(a["get_response_headers"] == same["get_response_headers"])
            for kind, n in (("get", a["requests"]), ("post", a["sent"])):
                for direction in ("request", "response"):
                    size = a[f"{kind}_{direction}_headers"]
                    require(n <= size <= n * 4096)
    return doc


def measure(get, post):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    return check(
        {
            "plan": PLAN_SHA,
            "reference": meter.PIN,
            "credit": CREDIT,
            "panels": {y: panel(y, get, post) for y in YEARS},
        }
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    group.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.measure or args.replay:
        with connection() as get, connection() as post:
            doc = measure(get, post)
        if args.measure:
            with FILE.open("xb") as stream:
                stream.write(base.canonical(doc))
            print(hashlib.sha256(FILE.read_bytes()).hexdigest())
        else:
            require(doc == read())
    else:
        doc = read()
        if args.offline:
            require(measure(local, local) == doc)
    for years in (MAIN, EXTRA):
        t = totals(doc, years)
        print(years, t["weeks"], t["episodes"])
        for name, a in t["arms"].items():
            print(
                name,
                a["requests"],
                a["unchanged"],
                a["sent"],
                a["within3h"],
                a["to_device"],
                a["to_seller"],
                a["total"],
            )

"""Charge three lossless encodings against the frozen first-hour trace in memory.

No serving API. All exchanges are generated from previously audited local data.
The dictionary variant is scoped to a single sequence of verified requests.
"""

import argparse
import gzip
import json
import platform
import ssl
from bisect import bisect_right
from collections import Counter
from pathlib import Path
from struct import Struct

from tools import offerwatch_catch_sync as wire
from tools.sale_times import unique

from . import catch_signal as audit
from . import catch_signal_meter as meter
from .catch_signal_floor import CHECKS
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-signal-pack.json"
PLAN = ROOT / "research/catch-signal-pack-plan.ko.md"
PLAN_PIN = "e640b8c034b8ef6ca5b23f5af33c3c676a20657328db29525135495897b1a0f8"
PIN = "8b3d8ae901bd1d5929971e9963704ef5a0a8f88c660ef4b594cd4e49b6d68ec3"
METHODS = ("json", "packed", "repeat")
PERIODS = (5, 15, 30, 60)
SERIES = audit.run.SERIES
BASE = {"version": wire.VERSION, "series": SERIES, "profile": wire.seller.PROFILE}
encode, decode = wire.wake.encode, wire.wake.decode
FRAME = Struct("!cH")
REQUEST = Struct("!I16s32s")
RESPONSE = Struct("!16sIQ32s")
FIELDS = {
    "evidence": ("profile", "sale", "saved", "series", "sha256"),
    "basket": (
        "at",
        "currency",
        "end",
        "fee",
        "quantity",
        "sku",
        "stock",
        "total",
        "unit",
        "until",
    ),
}
EMPTY = gzip.compress(b"", compresslevel=6, mtime=0)


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_PIN)
    code = Path(__file__).read_bytes()
    token = ('PIN = "' + PIN + '"\n').encode()
    need(code.count(b"\n" + token) == 1)
    return {
        "plan": PLAN_PIN,
        "observed": audit.PIN,
        "experiment": digest(code.replace(b"\n" + token, b'\nPIN = ""\n')),
        "tls": digest(Path(meter.__file__).read_bytes()),
        "wire": digest(Path(wire.__file__).read_bytes()),
    }


def packet(kind, body):
    need(type(body) is bytes and len(body) <= 16384 - FRAME.size)
    return FRAME.pack(kind, len(body)) + body


def unpack(data, kind):
    need(FRAME.size <= len(data) <= 16384)
    tag, size = FRAME.unpack_from(data)
    need(kind == tag and len(data) == FRAME.size + size)
    return data[FRAME.size :]


def request_body(row, method, last):
    """An exact sender-side match is necessary to emit a dictionary reference."""
    wire.check(row, SERIES)
    if method == "json":
        return b"J", encode(row)
    nonce = bytes.fromhex(row["nonce"])
    if (
        method == "repeat"
        and last
        and row["offset"] == last["size"]
        and row["prefix"] == last["sha256"]
    ):
        return b"D", nonce
    return b"R", REQUEST.pack(row["offset"], nonce, bytes.fromhex(row["prefix"]))


def restore_request(kind, body, last):
    if kind == b"J":
        result = decode(body)
        need(encode(result) == body)
    elif kind == b"D":
        need(last and len(body) == 16)
        result = dict(
            BASE, offset=last["size"], prefix=last["sha256"], nonce=body.hex()
        )
    else:
        need(kind == b"R" and len(body) == REQUEST.size)
        offset, nonce, prefix = REQUEST.unpack(body)
        result = dict(BASE, offset=offset, prefix=prefix.hex(), nonce=nonce.hex())
    wire.check(result, SERIES)
    return result


def same(header, row, last):
    return bool(
        last
        and header["sha256"] == last["sha256"] == row["prefix"]
        and header["size"] == last["size"] == row["offset"]
        and header["end"] == last["end"]
    )


def reply_body(raw, row, method, last):
    if method == "json":
        return b"V", raw
    head, payload = raw.split(b"\n", 1)
    data = decode(head)
    need(
        encode(data) == head
        and data == dict(row, size=data["size"], end=data["end"], sha256=data["sha256"])
    )
    nonce = bytes.fromhex(data["nonce"])
    if method == "repeat" and same(data, row, last) and payload == EMPTY:
        return b"U", nonce
    return b"A", RESPONSE.pack(
        nonce, data["size"], data["end"], bytes.fromhex(data["sha256"])
    ) + payload


def restore_reply(kind, body, row, last):
    if kind == b"V":
        return body
    if kind == b"U":
        need(last and len(body) == 16 and same(last, row, last))
        data = {**row, **last, "nonce": body.hex()}
        payload = EMPTY
    else:
        need(kind == b"A" and len(body) > RESPONSE.size)
        nonce, size, end, sha = RESPONSE.unpack_from(body)
        data = dict(row, size=size, end=end, sha256=sha.hex(), nonce=nonce.hex())
        payload = body[RESPONSE.size :]
    need(data["nonce"] == row["nonce"])
    return encode(data) + b"\n" + payload


def signals(record, times, seconds):
    """Preserve every change, duplicate, reconnection and the first pulse."""
    if seconds == 0:
        need(not record["hints"])
        return
    need(seconds in PERIODS)
    scheduled = []
    for at, number, opening in record["hints"]:
        if not number:
            continue
        i = bisect_right(times, at) - 1
        if not opening and i >= 0 and at - times[i] < 1000:
            scheduled.append(i)
            if i % (seconds // 5):
                continue
        yield at, "hint", number
    if record["hints"]:
        need(scheduled == list(range(720)))


def actions(record, times, seconds):
    events = list(signals(record, times, seconds))
    for wave in record["rounds"]:
        events.extend((a, "poll", n) for a, n, _ in wave["ticks"])
        events.extend((a, "sync", n) for a, _, n, _ in wave["reads"])
        for change in wave["changes"]:
            for key, field in (("evidence", "evidence_at"), ("basket", "ask")):
                if key in change:
                    events.append((change[field], key, change[key]))
    # At equal millisecond stamps, retain the stable generation order.
    return sorted(events, key=lambda evt: evt[0])


class Replay:
    def __init__(self, ctx, method, series_log):
        need(method in METHODS)
        self.ctx = ctx
        self.method = method
        self.raw = series_log
        self.stats = Counter()
        self.prior = b""
        self.rev = 0
        self.open()

    def open(self):
        self.channel = meter.Channel(self.ctx)
        self.last = None
        self.stats["sessions"] += 1
        self.stats["setup_bytes"] += self.total()
        exact(decode(self.move(True, b"S", encode(BASE))), BASE)
        need(self.move(False, b"K", b"") == b"")

    def total(self):
        return self.channel.rx + self.channel.tx

    def finish(self, orderly):
        if orderly:
            start = self.total()
            self.channel.close()
            self.stats["close_bytes"] += self.total() - start
        self.stats["rx"] += self.channel.rx
        self.stats["tx"] += self.channel.tx

    def move(self, inbound, tag, body):
        data = packet(tag, body)
        before = self.total()
        result = self.channel.send(inbound, data)
        need(result == data)
        size = self.total() - before
        need(size >= len(data))
        self.stats["content"] += len(data)
        self.stats["messages"] += 1
        self.stats["record_bytes"] += size
        return unpack(result, tag)

    def number(self, kind, n):
        need(type(n) is int and 0 <= n <= 25)
        if kind == "poll":
            need(self.move(True, b"Q", b"") == b"")
        if not n:
            need(kind == "poll" and self.move(False, b"!", b"") == b"")
            self.stats["missed_poll"] += 1
            return
        tag = b"H" if kind == "hint" else b"N"
        raw = (f"id: {n}\ndata: {n}\n\n" if kind == "hint" else f"{n}\n").encode(
            "ascii"
        )
        if self.method == "json":
            value = self.move(False, tag, raw)
        else:
            (number,) = self.move(False, tag, bytes([n]))
            value = (
                f"id: {number}\ndata: {number}\n\n" if kind == "hint" else f"{number}\n"
            ).encode("ascii")
        need(value == raw)

    def price(self, n):
        row = wire.request(SERIES, self.prior)
        tag, body = request_body(row, self.method, self.last)
        sent = restore_request(tag, self.move(True, tag, body), self.last)
        exact(row, sent)
        if not n:
            need(self.move(False, b"!", b"") == b"")
            self.stats["missed_sync"] += 1
            return
        need(n in (self.rev, self.rev + 1))
        raw = self.raw[n]
        need(raw.startswith(self.prior))
        end = decode(raw.splitlines()[-1])[3]
        header = dict(sent, size=len(raw), end=end, sha256=digest(raw))
        zipped = gzip.compress(raw[len(self.prior) :], compresslevel=6, mtime=0)
        original = encode(header) + b"\n" + zipped
        tag, body = reply_body(original, sent, self.method, self.last)
        answer = restore_reply(tag, self.move(False, tag, body), row, self.last)
        need(answer == original)
        result, meta = wire.unpack(self.prior, row, answer)
        need(result == raw and meta["lines"] == n)
        self.stats["unchanged" if self.rev == n else "advance"] += 1
        self.stats["short_reply"] += int(tag == b"U")
        self.rev, self.prior = n, result
        self.last = {k: meta[k] for k in ("end", "sha256")} | {"size": len(raw)}

    def check(self, key, data):
        fields = FIELDS[key]
        need(set(data) == set(fields))
        request = CHECKS[key]
        tag = b"E" if key == "evidence" else b"B"
        exact(decode(self.move(True, tag, encode(request))), request)
        if self.method == "json":
            received = self.move(False, tag, encode(data))
        else:
            packed = encode([data[k] for k in fields])
            values = decode(self.move(False, tag, packed))
            received = encode(dict(zip(fields, values, strict=True)))
        need(encode(data) == received)

    def run(self, events, down):
        for t, kind, item in events:
            if t >= down and self.stats["sessions"] == 1:
                self.finish(False)
                self.open()
            before = self.total()
            if kind == "sync":
                self.price(item)
            elif kind in ("hint", "poll"):
                self.number(kind, item)
            else:
                self.check(kind, item)
            self.stats[kind] += 1
            self.stats[kind + "_bytes"] += self.total() - before
        self.finish(True)
        need(
            self.rev == 25
            and self.prior == self.raw[25]
            and self.stats["sessions"] == 2
        )
        return self.stats


def sensitivity(seconds):
    """How long until a scheduled pulse or a repair after losing both hints?"""
    need(seconds in PERIODS)
    waits = [
        min((2500 - t) % (seconds * 1000), (30000 - t) % 60000) for t in range(60000)
    ]
    return {"possible": sum(x < 1370 for x in waits), "max_wait": max(waits)}


def config():
    return {"python": platform.python_version(), "library": ssl.OPENSSL_VERSION}


def codes(arm):
    return PERIODS if arm == "echo" else (0,)


def cases():
    for method in METHODS:
        for n in (1, 10):
            for arm in ("poll", "echo"):
                for seconds in codes(arm):
                    group = f"{arm}-{n}"
                    yield f"{method}/{group}/{seconds}", method, group, n, seconds


def measure():
    snapshot = sources()
    doc = audit.read(False)
    audit.grade(doc, False)
    rows = doc["journal"].encode().splitlines(keepends=True)
    raw = [b"".join(rows[:i]) for i in range(len(rows) + 1)]
    out = {}
    devices = {
        k: audit.expand(v)
        for k, v in doc["devices"].items()
        if k.startswith(("poll-", "echo-"))
    }
    with meter.contexts() as ctx:
        for case, method, group, n, seconds in cases():
            results = []
            for slot in range(n):
                record = devices[f"{group}-{slot}"]
                schedule = actions(record, doc["pulses"]["times"], seconds)
                lane = Replay(ctx, method, raw)
                counts = lane.run(schedule, doc["waves"][-1]["down"])
                results.append(dict(counts))
            attempts = [
                meter.failed_hello(ctx) for _ in range(doc["stats"][group]["offline"])
            ]
            out[case] = {"devices": results, "attempts": attempts}
    exact(sources(), snapshot)
    return {
        "sources": snapshot,
        "runtime": config(),
        "cases": out,
        "loss": {str(s): sensitivity(s) for s in PERIODS},
    }


def grade(result):
    exact(result["sources"], sources())
    exact(result["loss"], {str(s): sensitivity(s) for s in PERIODS})
    doc = audit.read(False)
    groups = audit.grade(doc, False)["groups"]
    exact(sorted(result["cases"]), sorted(c[0] for c in cases()))
    out = {}
    for case, method, group, n, seconds in cases():
        data = result["cases"][case]
        measured = groups[group]
        attempts = data["attempts"]
        need(
            len(attempts) == measured["offline"]
            and all(type(v) is int and v > 0 for v in attempts)
        )
        need(len(data["devices"]) == n)
        totals = Counter()
        for raw in data["devices"]:
            need(all(type(v) is int and v >= 0 for v in raw.values()))
            stats = Counter(raw)
            need(stats["sessions"] == 2 and stats["advance"] == 25)
            need(stats["unchanged"] == (60 if seconds else 0))
            need(stats["short_reply"] == (60 if method == "repeat" and seconds else 0))
            need(
                stats["sync"]
                == stats["advance"] + stats["unchanged"] + stats["missed_sync"]
            )
            need(stats["hint"] == (48 + 3600 // seconds if seconds else 0))
            need(
                stats["messages"]
                == 4
                + stats["hint"]
                + 2 * sum(stats[k] for k in ("poll", "sync", "evidence", "basket"))
            )
            need(
                stats["rx"] + stats["tx"]
                == stats["setup_bytes"] + stats["close_bytes"] + stats["record_bytes"]
            )
            need(
                stats["rx"] > 0
                and stats["tx"] > 0
                and stats["content"] < stats["record_bytes"]
            )
            totals.update(stats)
        need(totals["sync"] == measured["attempts"])
        need(totals["advance"] + totals["unchanged"] == measured["success"])
        need(totals["evidence"] + totals["basket"] == measured["check"])
        need(totals["basket"] == measured["carts"])
        need(totals["poll"] == measured.get("ticks", 0))
        need(totals["poll"] - totals["missed_poll"] == measured.get("numbered", 0))
        if seconds:
            need(totals["hint"] + (720 - 3600 // seconds) * n == measured["frames"])
        size = totals["rx"] + totals["tx"] + sum(attempts)
        out[case] = {
            "bytes": size,
            "opening": totals["setup_bytes"] + sum(attempts),
            "hints": totals["hint_bytes"],
            "sync": totals["sync_bytes"],
            "checks": totals["evidence_bytes"] + totals["basket_bytes"],
            "reference": groups[f"poll-{n}"]["bytes"],
        }
        if seconds:
            matched = out[f"{method}/poll-{n}/0"]["bytes"]
            out[case].update(
                matched=matched,
                ten=matched >= 10 * size,
                hundred=matched >= 100 * size,
                vs_prior_100=groups[f"poll-{n}"]["bytes"] >= 100 * size,
            )
    return out


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    result = json.loads(raw, object_pairs_hook=unique)
    need(canonical(result) == raw)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        need(FILE.resolve() == FILE and not FILE.exists())
        result = measure()
        grade(result)
        with FILE.open("xb") as f:
            f.write(canonical(result))
        print(digest(FILE.read_bytes()))
    else:
        result = read()
        retained = grade(result)
        if args.replay:
            fresh = measure()
            current = grade(fresh)
            if fresh["runtime"] == result["runtime"]:
                exact(result, fresh)
            else:
                print("Local TLS runtime", fresh["runtime"])
                print("Replayed costs", current)
        print("Recorded costs", json.dumps(retained, sort_keys=True))

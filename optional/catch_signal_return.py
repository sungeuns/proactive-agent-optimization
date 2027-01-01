"""Bounded older-cursor experiments for the local Signal lab. No listener."""

import base64
import gzip
import json
import sys
import threading
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import unique

from . import catch_signal_load as lab
from .catch_signal_load import (
    READERS,
    ROOT,
    SERIES,
    SIZES,
    N,
    canonical,
    digest,
    exact,
    need,
    stage,
    wire,
)

PLAN = ROOT / "research/catch-signal-return-plan.ko.md"
PLAN_SHA = "eaf7504ba810012bfd33c4a21d31b3cd768f9d7833dc18ca883fb28c48155618"
FILE = ROOT / "results/measured/catch-signal-return.json"
PIN = "04e6a3d2b1e3abd1e0ebe42aac3f41850a190b0f8d346d3cf1e3ce299e71e954"
ARMS = ("original_ten", "stage_ten", "direct", "shared")
ROUNDS = range(22, 26)
SLOTS, MAX_INPUT, MAX_MEMBER = 8, 65536, 16384
wake = wire.wake


def compress(raw):
    return gzip.compress(raw, compresslevel=6, mtime=0)


class Slot:
    """One replaceable public gzip member. Never retain a request or journal."""

    def __init__(self):
        self.lock = threading.Lock()
        self.key = None
        self.data = b""
        self.reused = 0

    def get(self, item, offset):
        suffix = memoryview(item.raw)[offset:]
        if len(suffix) > MAX_INPUT:
            return compress(suffix)
        key = item.digest, offset
        with self.lock:
            if key == self.key:
                self.reused += 1
                return self.data
            payload = compress(suffix)
            if len(payload) <= MAX_MEMBER:
                self.key, self.data = key, payload
            return payload


class Returning:
    """Keep Stage's gate and request checks. Replace only its private fallback."""

    def __init__(self, series, path, *, shared):
        self._front = stage.Stage(series, path, parallel=READERS)
        self._front.log = self.log = deque(maxlen=1)
        self._front.fallback = self._older
        self.slots = [Slot() for _ in range(SLOTS)] if shared else []

    def __call__(self, env, start_response):
        return self._front(env, start_response)

    def refresh(self):
        self._front.refresh()

    def _older(self, env, start_response):
        # Stage already checked the transport and length, validated the row
        # and rewound the exact bytes. Its ERRORS handler also covers this call.
        front = self._front
        message = env["wsgi.input"].read(513)
        need(
            type(message) is bytes and len(message) == int(env["CONTENT_LENGTH"]) <= 512
        )
        row = wake.decode(message)
        need(wake.encode(row) == message)
        offset = wire.check(row, front.series)
        # Capture one immutable generation even if refresh ran during dispatch.
        item = front.current
        need(offset <= len(item.raw) and (not offset or item.raw[offset - 1] == 10))
        need(wire.seller.stamp(memoryview(item.raw)[:offset]) == row["prefix"])
        need(item.end <= wake.millis() // 1000)
        if self.slots:
            payload = self.slots[int(row["prefix"][-1], 16) % SLOTS].get(item, offset)
        else:
            payload = compress(memoryview(item.raw)[offset:])
        header = wake.encode(
            dict(row, size=len(item.raw), end=item.end, sha256=item.digest)
        )
        need(len(header) + 1 <= 1024 and len(header) + 1 + len(payload) <= wire.BOUND)
        # A file replacement or completed refresh during compression is a hold.
        if wake.source.load(front.path) != item.raw or front.current is not item:
            return front.reply(start_response, "503 Service Unavailable")
        return front.reply(start_response, "200 OK", header + b"\n" + payload)


def sources():
    identity = lab.sources()
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    token = f'PIN = "{PIN}"'.encode()
    need(code.count(token) == 1)
    return {
        "plan": PLAN_SHA,
        "code": digest(code.replace(token, b"PIN = " + b'"' * 2)),
        "prior": identity,
    }


def groups(rev):
    yield "serial", [rev - 1]
    if rev in ROUNDS:
        for name, cursors in (
            ("same", [rev - 3] * READERS),
            ("mixed", [rev - i for i in range(2, 21, 2)]),
            ("ready", [(0, rev, rev - 1)[i % 3] for i in range(READERS)]),
        ):
            yield name + "_first", cursors
            yield name + "_repeat", cursors


def keys(rev):
    return {0, rev} | {i for _, cursors in groups(rev) for i in cursors}


def cases(label, rev, name, cursors, history, arm):
    for i, cursor in enumerate(cursors):
        prior = history[cursor]
        message = lab.challenge(("return", label, rev, name, arm), i, prior)
        yield message, prior, f"{rev}/{cursor}"


def verify(headers, body):
    need(len(headers) == 1)
    status = headers[0][0]
    need(status in ("200 OK", "400 Bad Request", "503 Service Unavailable"))
    need((status == "200 OK") == bool(body))
    need(
        headers[0][1]
        == [
            ("Cache-Control", "no-store"),
            ("Content-Type", "application/octet-stream"),
            ("Content-Length", str(len(body))),
        ]
    )
    return int(status[:3])


def exercise(pool, apps, records, raw, rev, packets):
    gate = threading.Barrier(READERS) if len(records) > 1 else None
    envs = [lab.environ(canonical(row)[:-1]) for row, _, _ in records]
    if gate:
        jobs = [
            pool.submit(lab.exercise, a, env, gate)
            for a, env in zip(apps, envs, strict=True)
        ]
        results = [j.result() for j in jobs]
    else:
        results = [lab.exercise(apps[0], envs[0], None)]
    first = min(r[0] for r in results)
    rows = []
    for (message, prior, key), result in zip(records, results, strict=True):
        start, elapsed, cpu, headers, body = result
        status = verify(headers, body)
        if body:
            need(body == lab.packet(message, raw, rev, packets[key]))
            restored, meta = wire.unpack(prior, message, body)
            need(restored == raw and meta["lines"] == rev)
        rows.append(
            [start - first, elapsed, cpu, status, digest(body) if body else None]
        )
    return rows


def invalid(history, label, arm):
    base = history[22]
    row = lab.challenge(("return", label, "invalid", arm), 0, base)
    for key, value in (
        ("prefix", "0" * 64),
        ("offset", False),
        ("profile", "wrong"),
        ("series", "other"),
        ("nonce", "1" * 31),
        ("version", "wrong"),
        ("extra", 0),
    ):
        yield key, lab.environ(canonical(row | {key: value})[:-1])
    for key, old in (("partial", base[:-1]), ("past", history[-1] + b"\n")):
        yield key, lab.environ(canonical(lab.request(old, row["nonce"]))[:-1])
    yield "noncanonical", lab.environ(canonical(row))
    yield "cookie", lab.environ(canonical(row)[:-1]) | {"HTTP_COOKIE": "x"}


def snapshot(app, history, packets, previous_hits):
    # Read only after all threads have returned. No retention of request
    # material in the implementation, trial evidence lives outside it.
    revs = {digest(raw): n for n, raw in enumerate(history)}
    offsets = {len(raw): n for n, raw in enumerate(history)}
    entries = []
    for slot in app.slots:
        key = None
        if slot.key:
            version, offset = slot.key
            key = f"{revs[version]}/{offsets[offset]}"
            need(slot.data == packets[key])
        entries.append(key)
    hits = sum(s.reused for s in app.slots)
    return hits, {
        "members": entries,
        "hits": hits - previous_hits,
        "stored": sum(len(s.data) for s in app.slots),
    }


def measure_case(label, path, pool):
    prepared = {
        "stage_ten": stage.Stage(SERIES, path),
        "direct": Returning(SERIES, path, shared=False),
        "shared": Returning(SERIES, path, shared=True),
    }
    apps = {
        "original_ten": [wire.application(SERIES, path) for _ in range(READERS)],
        **{k: [v] * READERS for k, v in prepared.items()},
    }
    history = [b""]
    logs = {arm: [] for arm in prepared}
    stale, packets, calls, slots = {}, {}, {}, {}
    reused = 0
    for rev, (csv, raw) in enumerate(lab.tables(SIZES[label]), 1):
        wire.seller.publish(SERIES, path, csv)
        need(path.read_bytes() == raw)
        history.append(raw)
        for i in keys(rev):
            packets[f"{rev}/{i}"] = lab.compress(raw[len(history[i]) :])
        if rev == N:
            for name, app in prepared.items():
                row = lab.challenge(("return", label, "stale", name), 0, history[22])
                env = lab.environ(canonical(row)[:-1])
                stale[name] = verify(*lab.exercise(app, env, None)[3:])
        for name in rotate(tuple(prepared), rev - 1):
            app = prepared[name]
            app.refresh()
            logs[name].append(app.log[-1])
        for i, (name, cursors) in enumerate(groups(rev)):
            group = f"{rev}/{name}"
            calls[group] = {}
            for arm in rotate(ARMS, rev - 1 + i):
                records = list(cases(label, rev, name, cursors, history, arm))
                calls[group][arm] = exercise(
                    pool, apps[arm], records, raw, rev, packets
                )
            if name != "serial":
                reused, slots[group] = snapshot(
                    prepared["shared"], history, packets, reused
                )
    return {
        "calls": calls,
        "slots": slots,
        "stale": stale,
        "logs": logs,
        "invalid": {
            arm: {
                k: verify(*lab.exercise(apps[arm][0], env, None)[3:])
                for k, env in invalid(history, label, arm)
            }
            for arm in ARMS
        },
        "payloads": {
            key: base64.b64encode(value).decode("ascii")
            for key, value in packets.items()
        },
    }


def rotate(items, count):
    i = count % len(items)
    return items[i:] + items[:i]


def measure():
    identity = sources()
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(READERS) as pool:
        rows = {
            label: measure_case(label, Path(tmp).resolve() / label, pool)
            for label in SIZES
        }
    exact(sources(), identity)
    return {"sources": identity, "cases": rows}


def unpack(payloads, history):
    # Validate the archived members without relying on the current host's
    # gzip byte choices. The live check compares every output byte.
    packets = {}
    for rev in range(1, N + 1):
        for i in keys(rev):
            key = f"{rev}/{i}"
            suffix = history[rev][len(history[i]) :]
            value = payloads.get(key)
            need(type(value) is str and len(value) <= 2 * len(suffix) + 100)
            body = base64.b64decode(value, validate=True)
            need(body[:9] == bytes.fromhex("1f8b08000000000000"))
            stream = zlib.decompressobj(31)
            try:
                need(stream.decompress(body, len(suffix) + 1) == suffix)
            except zlib.error:
                raise ValueError("Corrupt archived member") from None
            need(stream.eof and not stream.unused_data and not stream.unconsumed_tail)
            packets[key] = body
    need(set(packets) == set(payloads))
    return packets


def validate_log(rows, history, packets):
    cpu = elapsed = ready = peak = 0
    for rev, (raw, record) in enumerate(zip(history[1:], rows, strict=True), 1):
        size = sum(len(packets[f"{rev}/{k}"]) for k in {0, rev - 1, rev})
        for field in ("cpu_ns", "elapsed_ns", "ready"):
            need(type(record[field]) is int and record[field] > 0)
        need(
            record["ready"] >= ready
            and record["ready"] // 1000 >= lab.WHEN + (rev - 1) * 60
        )
        ready = record["ready"]
        exact(
            record,
            {
                "bytes": len(raw),
                "sha256": digest(raw),
                "stored": size,
                "ready": ready,
                "cpu_ns": record["cpu_ns"],
                "elapsed_ns": record["elapsed_ns"],
            },
        )
        cpu += record["cpu_ns"]
        elapsed += record["elapsed_ns"]
        peak = max(peak, size)
    return {"cpu_ns": cpu, "elapsed_ns": elapsed, "peak_stored": peak}


def validate_slots(history, packets, rev, cursors, previous, record):
    # Same-position requests share a lock. For distinct positions with a
    # collision, the last thread to acquire that lock owns the slot.
    options = [set() for _ in range(SLOTS)]
    for i in cursors:
        if i in (0, rev - 1, rev):
            continue
        key = f"{rev}/{i}"
        need(
            len(history[rev]) - len(history[i]) <= MAX_INPUT
            and len(packets[key]) <= MAX_MEMBER
        )
        options[int(digest(history[i])[-1], 16) % SLOTS].add(key)
    new = record["members"]
    low = high = sum(i not in (0, rev - 1, rev) for i in cursors) - sum(
        map(len, options)
    )
    for old, choices, now in zip(previous, options, new, strict=True):
        need(now in choices if choices else now == old)
        if old in choices:
            low += len(choices) == 1
            high += len(choices) == 1 or old != now
    hits = record["hits"]
    need(type(hits) is int and low <= hits <= high)
    stored = sum(len(packets[key]) for key in new if key)
    need(stored <= SLOTS * MAX_MEMBER)
    exact(record, {"members": new, "hits": hits, "stored": stored})
    return new


def validate_rows(rows, records, history, rev, arm, name, packets):
    need(len(rows) == len(records) and min(r[0] for r in rows) == 0)
    for row, (message, _, key) in zip(rows, records, strict=True):
        start, wall, cpu, code, proof = row
        need(all(type(k) is int and k >= 0 for k in (start, wall, cpu, code)))
        need(wall and cpu and code in (200, 503))
        if code == 503:
            need(
                proof is None
                and arm == "stage_ten"
                and name.startswith(("same_", "mixed_"))
            )
        else:
            exact(proof, digest(lab.packet(message, history[rev], rev, packets[key])))
    need(any(r[3] == 200 for r in rows))


def grade_case(label, doc):
    need(set(doc) == {"payloads", "calls", "slots", "stale", "invalid", "logs"})
    history = [b""] + [raw for _, raw in lab.tables(SIZES[label])]
    packets = unpack(doc["payloads"], history)
    exact(doc["stale"], {k: 503 for k in ARMS[1:]})
    exact(
        doc["invalid"],
        {arm: {k: 400 for k, _ in invalid(history, label, arm)} for arm in ARMS},
    )
    need(set(doc["logs"]) == set(ARMS[1:]))
    expected = {f"{r}/{name}" for r in range(1, N + 1) for name, _ in groups(r)}
    need(set(doc["calls"]) == expected)
    need(set(doc["slots"]) == {key for key in expected if not key.endswith("/serial")})
    prior = [None] * SLOTS
    by_name = {name: [] for name, _ in groups(N)}
    reused = {name: 0 for name in by_name if name != "serial"}
    for rev in range(1, N + 1):
        for name, cursors in groups(rev):
            key = f"{rev}/{name}"
            group = doc["calls"][key]
            need(set(group) == set(ARMS))
            for arm, rows in group.items():
                records = list(cases(label, rev, name, cursors, history, arm))
                validate_rows(rows, records, history, rev, arm, name, packets)
            if name != "serial":
                record = doc["slots"][key]
                prior = validate_slots(history, packets, rev, cursors, prior, record)
                reused[name] += record["hits"]
            by_name[name].append(group)
    summary = {}
    for arm in ARMS:
        prepared = (
            validate_log(doc["logs"][arm], history, packets)
            if arm in ARMS[1:]
            else None
        )
        series = {k: [g[arm] for g in v] for k, v in by_name.items()}
        bursts = [
            g for name, values in series.items() if name != "serial" for g in values
        ]
        total = lab.stats(series["serial"] + bursts)
        total["all_cpu_ns"] = total["cpu_ns"] + (prepared["cpu_ns"] if prepared else 0)
        summary[arm] = {
            "prepared": prepared,
            "groups": {k: lab.stats(v) for k, v in series.items()},
            "bursts": lab.stats(bursts),
            "total": total,
        }
    return {
        "arms": summary,
        "bytes": len(history[-1]),
        "reused": reused,
        "peak_extra": max(v["stored"] for v in doc["slots"].values()),
    }


def grade(doc):
    exact(doc["sources"], sources())
    need(set(doc) == {"sources", "cases"} and set(doc["cases"]) == set(SIZES))
    return {label: grade_case(label, doc["cases"][label]) for label in SIZES}


def archive():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc))
    return doc


def run(args):
    if args:
        need(args in (["--measure"], ["--replay"]))
        if args == ["--measure"]:
            need(not PIN and not FILE.exists() and FILE.resolve() == FILE)
        doc = measure()
        result = grade(doc)
        raw = canonical(doc)
        if args == ["--measure"]:
            with FILE.open("xb") as f:
                f.write(raw)
        print(len(raw), digest(raw))
    else:
        result = grade(archive())
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    run(sys.argv[1:])

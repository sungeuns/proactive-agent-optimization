"""Small local WSGI bursts separating precomputation from admission limits."""

import base64
import gzip
import hashlib
import io
import json
import sys
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from tools import offerwatch_catch_sync as wire
from tools.sale_times import unique

from . import catch_signal_stage as stage
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-signal-load-plan.ko.md"
PLAN_SHA = "63393f8213a85124f9de84a59eb40536e4cf4ff30128a2d6a4e3bfb0e483f3da"
FILE = ROOT / "results/measured/catch-signal-load.json"
PIN = "f17dfe2bba3b4719717b4a5330ea42b82d0cc1d19d7a062e0f06a88d09e5e6e6"
SERIES = "Coast"
ARMS = ("original_one", "original_ten", "stage_one", "stage_ten")
SIZES = {"pair": 2, "catalog": 2000}
CURSORS = {"cold": 0, "unchanged": 25, "previous": 24, "behind": 22}
N, READERS = 25, 10
WHEN = 1700000000


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    token = f'PIN = "{PIN}"'.encode()
    need(code.count(token) == 1)
    return {
        "plan": PLAN_SHA,
        "code": digest(code.replace(token, b"PIN = " + b'"' * 2)),
        **{
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (
                stage,
                wire,
                wire.seller,
                wire.seller.feed,
                wire.wake.source,
                wire.wake.ring.follow,
                wire.seller.pages,
            )
        },
    }


def tables(size):
    """Return synthetic exports and an independent byte oracle at every step."""
    previous = {}
    raw = b""
    extra = {k: 2000 + 100 * ((97 * k) % 900) for k in range(2, size)}
    for tick in range(N):
        second = WHEN + tick * 60
        at = datetime.fromtimestamp(second, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        unit = 98000 if tick % 4 == 1 else 95000
        fee = 7000 if tick % 4 == 3 else 4000
        if tick and extra:
            for j in range(40):
                index = 2 + (j + 40 * (tick - 1)) * 71 % len(extra)
                extra[index] += 100
        prices = [(unit, fee), (120000, fee)] + [(p, 4000) for p in extra.values()]
        lines = ["id,mpn,price,shipping,availability,observed_at"]
        changes = []
        for k, (price, ship) in enumerate(prices):
            sku = f"SKU{k:04}"
            lines.append(f"{sku},WC-{44 + k},{price} KRW,KR:::{ship} KRW,in_stock,{at}")
            if previous.get(sku) != price + ship:
                previous[sku] = price + ship
                changes.append([sku, price + ship])
        need(
            len(changes)
            == (size if tick == 0 else 1 + int(tick % 4 in (0, 3)) + 40 * bool(extra))
        )
        raw += canonical(
            [
                "OfferWatch-Pages-1",
                SERIES,
                second - 60 if tick else 0,
                second,
                [[second, changes]],
            ]
        )
        yield ("\n".join(lines) + "\n").encode("ascii"), raw


def request(prior, nonce):
    return {
        "version": "OfferWatch-Sync-1",
        "profile": "KR-single-no-extras-v1",
        "nonce": nonce,
        "series": SERIES,
        "prefix": digest(prior),
        "offset": len(prior),
    }


def environ(message):
    return {
        "wsgi.url_scheme": "https",
        "REQUEST_METHOD": "POST",
        "PATH_INFO": "/offerwatch/v1/sync",
        "CONTENT_TYPE": "application/json",
        "HTTP_CACHE_CONTROL": "no-store",
        "CONTENT_LENGTH": str(len(message)),
        "wsgi.input": io.BytesIO(message),
    }


def exercise(app, env, gate):
    headers = []

    def respond(status, fields):
        headers.append((status, fields))

    if gate is not None:
        gate.wait(timeout=10)
    start = time.monotonic_ns()
    cpu = time.thread_time_ns()
    body = b"".join(app(env, respond))
    work = time.thread_time_ns() - cpu
    elapsed = time.monotonic_ns() - start
    return start, elapsed, work, headers, body


def challenge(tag, slot, prior):
    # A distinct, reproducible test vector per call, never a live challenge.
    nonce = hashlib.sha256(canonical([*tag, slot])).hexdigest()[:32]
    return request(prior, nonce)


def packet(row, raw, rev, member):
    # Independent of the endpoint's own JSON, gzip header and cursor checks.
    return (
        canonical(
            row
            | {"size": len(raw), "end": WHEN + (rev - 1) * 60, "sha256": digest(raw)}
        )
        + member
    )


def clients(path):
    one = wire.application(SERIES, path)
    replicas = [wire.application(SERIES, path) for _ in range(READERS)]
    staged = {
        k: stage.Stage(SERIES, path, parallel=n)
        for k, n in zip(ARMS[2:], (1, 10), strict=True)
    }
    return {
        ARMS[0]: [one] * READERS,
        ARMS[1]: replicas,
        **{k: [v] * READERS for k, v in staged.items()},
    }, staged


def arrive(pool, apps, raw, prior, rev, member, tag):
    requests = [challenge(tag, i, prior) for i in range(len(apps))]
    # Preconstruct envelopes before the barrier. Exclude independent validation
    # and the cost of computing reference responses from the timed interval.
    envs = [environ(canonical(r)[:-1]) for r in requests]
    if len(apps) == 1:
        results = [exercise(apps[0], envs[0], None)]
    else:
        gate = threading.Barrier(READERS)
        jobs = [
            pool.submit(exercise, a, e, gate) for a, e in zip(apps, envs, strict=True)
        ]
        results = [j.result() for j in jobs]
    first = min(r[0] for r in results)
    report = []
    for message, (start, wall, cpu, h, body) in zip(requests, results, strict=True):
        status = "200 OK" if body else "503 Service Unavailable"
        need(
            h
            == [
                (
                    status,
                    [
                        ("Cache-Control", "no-store"),
                        ("Content-Type", "application/octet-stream"),
                        ("Content-Length", str(len(body))),
                    ],
                )
            ]
        )
        if body:
            need(body == packet(message, raw, rev, member))
            recovered, meta = wire.unpack(prior, message, body)
            need(recovered == raw and meta["lines"] == rev)
        report.append(
            [start - first, wall, cpu, int(status[:3]), digest(body) if body else None]
        )
    return report


def compress(raw):
    return gzip.compress(raw, compresslevel=6, mtime=0)


def prepare_members(history, rev):
    cursors = {0, rev - 1, rev}
    if rev == N:
        cursors.update(CURSORS.values())
    return {
        f"{rev}/{i}": compress(history[rev][len(history[i]) :]) for i in sorted(cursors)
    }


def rotate(count):
    n = count % len(ARMS)
    return ARMS[n:] + ARMS[:n]


def measure_case(label, path, pool):
    apps, staged = clients(path)
    history = [b""]
    serial = []
    members = {}
    for rev, (csv, raw) in enumerate(tables(SIZES[label]), 1):
        wire.seller.publish(SERIES, path, csv)
        need(path.read_bytes() == raw)
        history.append(raw)
        members.update(prepare_members(history, rev))
        for name in ARMS[2:] if rev % 2 else reversed(ARMS[2:]):
            staged[name].refresh()
        calls = {}
        for name in rotate(rev - 1):
            calls[name] = arrive(
                pool,
                apps[name][:1],
                raw,
                history[rev - 1],
                rev,
                members[f"{rev}/{rev - 1}"],
                (label, "serial", rev, name),
            )
        serial.append(calls)

    bursts = {k: [] for k in CURSORS}
    for r in range(4):
        for i, (case, cursor) in enumerate(CURSORS.items()):
            calls = {}
            for name in rotate(i + r):
                calls[name] = arrive(
                    pool,
                    apps[name],
                    history[N],
                    history[cursor],
                    N,
                    members[f"{N}/{cursor}"],
                    (label, case, r, name),
                )
            bursts[case].append(calls)
    return {
        "payloads": {
            k: base64.b64encode(v).decode("ascii") for k, v in members.items()
        },
        "staged": {
            k: {"log": app.log, "hits": app.hits, "misses": app.misses}
            for k, app in staged.items()
        },
        "serial": serial,
        "bursts": bursts,
    }


def measure():
    identity = sources()
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(READERS) as pool:
        rows = {
            name: measure_case(name, Path(tmp).resolve() / name, pool) for name in SIZES
        }
    exact(sources(), identity)
    return {"sources": identity, "cases": rows}


def payloads(doc, history):
    expected = {f"{rev}/{i}" for rev in range(1, N + 1) for i in {0, rev - 1, rev}}
    expected.add(f"{N}/22")
    need(set(doc) == expected)
    out = {}
    for key, encoded in doc.items():
        rev, i = map(int, key.split("/"))
        raw = history[rev][len(history[i]) :]
        need(type(encoded) is str and len(encoded) <= 2 * len(raw) + 100)
        data = base64.b64decode(encoded, validate=True)
        need(data[:9] == bytes.fromhex("1f8b08000000000000"))
        member = zlib.decompressobj(31)
        try:
            need(member.decompress(data, len(raw) + 1) == raw)
        except zlib.error:
            raise ValueError("Corrupt archived member") from None
        need(member.eof and not member.unused_data and not member.unconsumed_tail)
        out[key] = data
    return out


def validate_calls(calls, history, packets, rev, cursor, tag):
    count = 1 if tag[1] == "serial" else READERS
    need(set(calls) == set(ARMS))
    for arm, rows in calls.items():
        need(len(rows) == count and min(r[0] for r in rows) == 0)
        for i, (start, duration, cpu, status, receipt) in enumerate(rows):
            need(all(type(n) is int and n >= 0 for n in (start, duration, cpu, status)))
            need(duration and cpu and status in (200, 503))
            if status == 503:
                need(receipt is None)
                continue
            message = challenge((*tag, arm), i, history[cursor])
            expected = packet(message, history[rev], rev, packets[f"{rev}/{cursor}"])
            exact(receipt, digest(expected))
        successes = sum(r[3] == 200 for r in rows)
        need(successes > 0)
        if arm == "original_ten" or (arm == "stage_ten" and tag[1] != "behind"):
            need(successes == count)


def stats(groups):
    rows = [r for group in groups for r in group]
    ok = [r for r in rows if r[3] == 200]
    cpu = sum(r[2] for r in rows)
    return {
        "attempts": len(rows),
        "ok": len(ok),
        "busy": len(rows) - len(ok),
        "cpu_ns": cpu,
        "cpu_per_ok_ns": round(cpu / len(ok)),
        "median_ok_ns": median(r[1] for r in ok),
        "median_skew_ns": median(max(r[0] for r in group) for group in groups),
        "median_span_ns": median(max(r[0] + r[1] for r in group) for group in groups),
        "span_ns": sum(max(r[0] + r[1] for r in group) for group in groups),
    }


def prep(doc, history, packets, arm, summary):
    need(set(doc) == {"log", "hits", "misses"})
    cpu = wall = peak = 0
    hit = summary["summary"]["ok"] - summary["bursts"]["behind"]["ok"]
    exact(doc["hits"], N + hit)
    misses = doc["misses"]
    need(
        type(misses) is int
        and summary["bursts"]["behind"]["ok"] <= misses <= 4 * READERS
    )
    if arm == "stage_ten":
        need(misses == 4 * READERS)
    ready = 0
    for i, (item, raw) in enumerate(zip(doc["log"], history[1:], strict=True), 1):
        stored = sum(len(packets[f"{i}/{k}"]) for k in {0, i - 1, i})
        for field in ("ready", "cpu_ns", "elapsed_ns"):
            need(type(item[field]) is int and item[field] > 0)
        need(item["ready"] >= ready and item["ready"] // 1000 >= WHEN + (i - 1) * 60)
        ready = item["ready"]
        exact(
            item,
            {
                "sha256": digest(raw),
                "bytes": len(raw),
                "stored": stored,
                "ready": ready,
                "cpu_ns": item["cpu_ns"],
                "elapsed_ns": item["elapsed_ns"],
            },
        )
        cpu += item["cpu_ns"]
        wall += item["elapsed_ns"]
        peak = max(peak, stored)
    return {
        "cpu_ns": cpu,
        "elapsed_ns": wall,
        "peak_stored": peak,
        "last_stored": stored,
        "hits": doc["hits"],
        "misses": misses,
    }


def grade_case(label, doc):
    need(set(doc) == {"payloads", "serial", "staged", "bursts"})
    history = [b""] + [raw for _, raw in tables(SIZES[label])]
    packets = payloads(doc["payloads"], history)
    serial = doc["serial"]
    need(len(serial) == N and set(doc["staged"]) == set(ARMS[2:]))
    for i, calls in enumerate(serial, 1):
        validate_calls(calls, history, packets, i, i - 1, (label, "serial", i))
    groups = doc["bursts"]
    need(set(groups) == set(CURSORS))
    for case, cursor in CURSORS.items():
        need(len(groups[case]) == 4)
        for r, calls in enumerate(groups[case]):
            validate_calls(calls, history, packets, N, cursor, (label, case, r))
    arms = {}
    for arm in ARMS:
        by_case = {k: [calls[arm] for calls in groups[k]] for k in CURSORS}
        burst = [g for bursts in by_case.values() for g in bursts]
        one = [calls[arm] for calls in serial]
        row = {
            "serial": stats(one),
            "bursts": {k: stats(v) for k, v in by_case.items()},
            "summary": stats(burst),
        }
        setup = 0
        if arm in ARMS[2:]:
            row["prepared"] = prep(doc["staged"][arm], history, packets, arm, row)
            setup = row["prepared"]["cpu_ns"]
        total = stats(one + burst)
        total["including_setup_ns"] = total["cpu_ns"] + setup
        total["including_setup_per_ok_ns"] = round(
            total["including_setup_ns"] / total["ok"]
        )
        row["total"] = total
        arms[arm] = row
    return {
        "bytes": len(history[-1]),
        "payload_bytes": {k: len(packets[f"{N}/{i}"]) for k, i in CURSORS.items()},
        "arms": arms,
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


def read():
    doc = archive()
    grade(doc)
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

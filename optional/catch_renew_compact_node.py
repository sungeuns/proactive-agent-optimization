"""Replay actual Compact fanout bytes through the isolated Node reader."""

import base64
import hashlib
import io
import json
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from tools import offerwatch_renew_compact_codec as codec
from tools import offerwatch_renew_compact_server as server
from tools import offerwatch_renew_compact_transport as transport
from tools import offerwatch_renew_switchboard_server as hub

from . import catch_renew_switchboard as observed

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-compact-node.json"
CLI = "tools/offerwatch_renew_compact.cjs"
JS = "tests/renew-compact-reader.cjs"
PLAN = "research/catch-renew-compact-node-plan.ko.md"
T = 1800000000


def need(value):
    if not value:
        raise ValueError("Compact Node replay mismatch")


def line(value):
    return json.dumps(value, separators=(",", ":")).encode("ascii") + b"\n"


class Sample:
    """Keep expected views independently from the wire encoding."""

    def __init__(self, name):
        self.name = name
        self.raw = bytearray()
        self.dates = []
        self.hash = hashlib.sha256()
        self.size = self.full = self.delta = self.hold = self.beat = 0

    def append(self, packet, source=None):
        self.raw.extend(packet)
        if packet == hub.BEAT:
            self.beat += 1
            return
        if packet == hub.HOLD:
            self.hold += 1
            expected = {"status": "hold"}
        else:
            _, after, at, nxt, rows = source
            self.dates.append(after)
            expected = {"v": 1, "at": at, "items": rows, "next": nxt, "more": False}
            if packet.startswith(b"data: [1,"):
                self.full += 1
            else:
                need(packet.startswith(b"data: [2,"))
                self.delta += 1
        out = line(expected)
        self.size += len(out)
        self.hash.update(out)

    def metrics(self):
        return {
            "frames": self.full + self.delta + self.hold + self.beat,
            "views": self.full + self.delta,
            "holds": self.hold,
            "size": self.size,
            "hash": self.hash.hexdigest(),
        }

    def summary(self):
        return {
            **self.metrics(),
            "full": self.full,
            "delta": self.delta,
            "heartbeats": self.beat,
            "wireBytes": len(self.raw),
            "wireHash": hashlib.sha256(self.raw).hexdigest(),
        }

    def compressed(self):
        class Capture(io.BytesIO):
            def close(self):
                self.complete = self.getvalue()
                super().close()

        body = Capture()
        writer = transport.Writer(body)
        packets = self.raw.split(b"\n\n")
        need(not packets.pop())
        for packet in packets:
            writer.write(packet + b"\n\n")
        writer.close()
        return body.complete

    def case(self, steps, gzip=False):
        return {
            "wire": base64.b64encode(self.compressed() if gzip else self.raw).decode(
                "ascii"
            ),
            "gzip": gzip,
            "dates": self.dates,
            "steps": steps,
        }


@contextmanager
def publisher():
    # Run the real output queue and replacement logic without a network listener.
    with tempfile.TemporaryDirectory() as tmp:
        fan = server.Fanout(tmp, None, 300, 0.08, 2)
        fan.mode.compact = True
        with fan.subscribe() as inbox:

            def emit(source, consume=True):
                if source is None:
                    packet = hub.HOLD
                else:
                    _, _, at, nxt, rows = source
                    fan.received = codec.parse_rows(at, nxt, rows)
                    packet = hub.encode(fan.received)
                fan.publish((inbox,), packet)
                if consume:
                    return inbox.get_nowait()

            yield emit


def store(record):
    sample = Sample(record["case"])
    with publisher() as emit:
        for i, source in enumerate(record["calls"]["signal"]):
            if i == 1 and sample.name == "race":
                need(record["fault"][0][0] == "captured")
                continue
            if i == 1 and sample.name == "retry":
                need(record["fault"][0][0] == "lost")
                source = None
            sample.append(emit(source), source)
            sample.append(hub.BEAT)
    return sample


def offer(uid, price=95000):
    return [uid, f"CL-{uid}", 120000, price, 5000, True, price, T - 1, T + 600]


def simulated(step, rows):
    at = T + step // 2
    return [None, at * 1000 + 100 + step % 2 * 100, at, None, rows]


def busy():
    sample = Sample("bulk")
    products = {i: offer(i) for i in range(1, 1001)}
    with publisher() as emit:
        for step in range(40):
            if step == 22:
                sample.append(emit(None))
            if step in (9, 15):
                del products[step]
                products[1000 + step] = offer(1000 + step)
            else:
                products[100] = offer(100, 95000 - step)
            source = simulated(step, list(products.values()))
            if step in (5, 27, 28):
                # The consumer has not taken the previous message yet. Fanout
                # must supersede the unseen change with an entire current view.
                emit(source, consume=False)
                continue
            packet = emit(source)
            if step in (6, 22, 29):
                need(packet.startswith(b"data: [1,"))
            sample.append(packet, source)
    return sample


def interrupted():
    # Insert a new full after the invalid frame. It must be ignored until the host
    # opens a fresh connection, even if the first price in that full is attractive.
    a = simulated(0, [offer(1), offer(2)])
    b = simulated(1, [offer(1, 94000), offer(2)])
    c = simulated(2, [offer(1, 93000), offer(2)])
    with publisher() as emit:
        start, missed, nxt = [emit(s) for s in (a, b, c)]
    need(missed.startswith(b"data: [2,") and nxt.startswith(b"data: [2,"))
    with publisher() as emit:
        restart = emit(c)
    gap = Sample("gap")
    gap.append(start, a)
    gap.raw.extend(nxt + restart)
    fresh = Sample("fresh")
    fresh.append(restart, c)
    return [gap, fresh]


def inputs():
    records = []
    for tag in ("guard", "guard-edges"):
        rows = observed.raw(tag)["records"]
        for rec in rows:
            observed.audit(rec)
            records.append(store(rec))
    need(len(records) == 12)
    return [*records, busy(), *interrupted()]


def run(args, raw=b"", code=0):
    result = subprocess.run(
        ["node", *args],
        input=raw,
        capture_output=True,
        cwd=ROOT,
        timeout=20,
        check=False,
    )
    need(result.returncode == code)
    return result.stdout, result.stderr


def cli():
    demo, err = run([CLI, "demo"])
    need(
        not err
        and [len(json.loads(s)["items"]) for s in demo.splitlines()] == [0, 1, 0]
    )
    now = int(time.time())
    ready = codec.parse_rows(now, None, [])
    retry = codec.full(8, ready)
    out, err = run([CLI], codec.full(1, ready) + hub.HOLD + retry, 2)
    original = {"v": 1, "at": now, "items": [], "next": None, "more": False}
    need(out == line(original) * 2)
    hold = line({"status": "hold"})
    reconnect = line({"status": "reconnect"})
    need(err == hold + reconnect)
    cases = [
        hub.HOLD + b"data: invalid\n\n",
        codec.full(1, ready._replace(at=now - 15)),
        b'data: {"private":"do-not-log"}\n\n',
        codec.delta(4, ready, 3, ready),
    ]
    for packet in cases:
        out, err = run([CLI], packet + retry, 2)
        need(
            not out
            and err == (hold if packet.startswith(hub.HOLD) else b"") + reconnect
        )
    return len(cases) + 2


def verify(samples):
    jobs = []
    expected = []
    for trial in samples:
        # Single chunks, varied packet boundaries and byte-at-a-time input.
        for steps in ([len(trial.raw)], [1, 2, 7, 16, 41, 257, 8192], [1]):
            jobs.append(trial.case(steps))
            expected.append(trial.metrics())
        jobs.append(trial.case([1, 2, 7, 16, 41, 257, 8192], gzip=True))
        expected.append(trial.metrics())
    out, err = run([JS, "--interop"], line(jobs))
    need(not err and json.loads(out) == expected)
    return len(jobs)


def derive():
    samples = inputs()
    stats, err = run([JS])
    need(not err)
    files = [
        PLAN,
        "research/catch-renew-compact-node-gzip-plan.ko.md",
        CLI,
        JS,
        "tools/offerwatch_renew_compact_server.py",
        "tools/offerwatch_renew_compact_codec.py",
        "tools/offerwatch_renew_compact_transport.py",
        "tools/offerwatch_renew_switchboard_server.py",
        "optional/catch_renew_compact_node.py",
    ]
    return {
        "sources": {
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in files
        },
        "storeInputs": {name: observed.PINS[name] for name in ("guard", "guard-edges")},
        "runs": verify(samples),
        "compressedRuns": len(samples),
        "cli": cli(),
        "nodeTests": json.loads(stats),
        "samples": {t.name: t.summary() for t in samples},
    }


def check():
    data = derive()
    need(data == json.loads(OUT.read_bytes()))
    return data


if __name__ == "__main__":
    result = check()
    print(
        "Node Compact",
        result["runs"],
        "runs",
        result["cli"],
        "CLI",
        result["nodeTests"],
    )

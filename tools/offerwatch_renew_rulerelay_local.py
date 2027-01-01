"""Local rehearsal. Read only an explicitly selected seller-approved snapshot."""

import os
import sys
import tempfile
from pathlib import Path

from .offerwatch_renew_rulerelay import (
    BAD,
    Watch,
    decode,
    encode,
    fields,
    number,
    require,
    timestamp,
    validate,
)


def replace(path, packet):
    raw = encode(packet) + b"\n"
    validate(packet, packet["channel"], packet["issued"], 86400000)
    require(len(raw) <= 65536)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def local(path):
    if path.is_symlink() or not path.is_file():
        return b""
    with path.open("rb") as stream:
        return stream.read(65537)


class Reader:
    """Use received material directly. Optionally consult a second local copy on expiry."""

    def __init__(self, channel, mode="quiet", budget=30, duration=150000, ttl=6000):
        require(mode in ("hold", "fast", "slow", "paced", "quiet", "expiry", "always"))
        self.mode = mode
        self.plan = Watch(
            channel, ttl, {"fast": 2000, "slow": 5000, "paced": 2000}.get(mode, 0)
        )
        self.budget = number(budget, 1, 1000000)
        self.duration = number(duration, 1000, 86400000)
        self.used = 0
        self.push_until = 0
        self.start = 0

    def step(self, now, packet, read=None):
        require(timestamp(now) >= self.plan.now)
        if not self.start:
            self.start = now
        if self.start + self.duration <= now:
            return {
                "why": None,
                "skip": "end",
                "next": None,
                "remaining": self.budget - self.used,
                "peek": False,
                "bytes": 0,
            }
        peek = False
        size = 0
        if packet is not None:
            status = self.plan.step(now, packet)
            if status["status"] == "replace":
                self.push_until = packet["until"]
        else:
            current = self.plan.feed
            peek = (
                self.mode == "always"
                or (self.mode == "quiet" and now >= self.push_until)
                or (
                    self.mode == "expiry"
                    and (not current or now >= current["until"] or self.plan.fault)
                )
            )
            source = None
            if peek:
                try:
                    raw = read() if read else b""
                    size = len(raw)
                    if size:
                        source = decode(raw)
                        require(source is not None)
                except (*BAD, OSError):
                    source = {}
            status = self.plan.step(now, source)
        why = status["why"]
        skip = None
        if why and why != "register":
            elapsed = (now - self.start) * self.budget
            if self.used >= self.budget:
                skip = "limit"
            elif (
                self.mode == "paced"
                and why in ("gap", "resume")
                and elapsed < (self.used + 1) * self.duration
            ):
                skip = "pace"
            else:
                self.used += 1
        if skip:
            why = None
        times = [self.start + self.duration]
        if status["next"]:
            times.append(status["next"])
        if (
            self.mode == "always"
            or self.mode == "quiet"
            and now >= self.push_until
            or self.mode == "expiry"
            and status["stale"]
        ):
            times.append(now + 1000)
        if self.mode == "quiet" and self.push_until > now:
            times.append(self.push_until)
        return {
            **status,
            "why": why,
            "skip": skip,
            "next": min(times),
            "remaining": self.budget - self.used,
            "peek": peek,
            "bytes": size,
        }


def run():
    try:
        require(len(sys.argv) in (2, 3))
        fallback = len(sys.argv) == 3
        if fallback:
            path = Path(sys.argv[2])
        reader = Reader(sys.argv[1], "quiet" if fallback else "paced", duration=151000)
        count = 0
        while raw := sys.stdin.buffer.readline(65537):
            count += 1
            require(count <= 50000)
            msg = decode(raw)
            fields(msg, "now packet")
            result = reader.step(
                msg["now"], msg["packet"], (lambda: local(path)) if fallback else None
            )
            sys.stdout.buffer.write(encode(result) + b"\n")
            sys.stdout.buffer.flush()
        require(count > 0)
    except (*BAD, OSError):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None

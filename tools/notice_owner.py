"""Pipe adapter for the pinned Handoff ZIP. Do not connect its stdin to a merchant."""

import os
import re
import select
import time

from tools.notice import c, h, require


def _read(proc, finish, limit):
    remain = finish - time.monotonic()
    require(remain > 0 and select.select([proc.stdout], [], [], remain)[0])
    return os.read(proc.stdout.fileno(), limit)


def _message(proc, finish):
    data = bytearray()
    while len(data) < 4096:
        chunk = _read(proc, finish, 4096 - len(data))
        require(chunk)
        data.extend(chunk)
        if b"\n" in chunk:
            require(data.count(b"\n") == 1 and data.endswith(b"\n"))
            return h.memory.parse(bytes(data))
    raise ValueError("Response too large")


def collect(proc, gate, window, *, trace=None, timeout=34):
    """Drive a local child. The host supplies a ready window and handles edits concurrently."""
    stages = []
    granted = False
    previous_id = None
    finish = time.monotonic() + timeout
    try:
        for _ in range(3):
            request = _message(proc, finish)
            phase = request["state"]
            if phase not in ("wait-ready", "confirm-ready"):
                require(_read(proc, finish, 1) == b"")
                require(
                    proc.wait(timeout=max(0, min(3, finish - time.monotonic()))) == 0
                )
                if phase == "checked":
                    require(granted and stages == ["wait-ready", "confirm-ready"])
                return request
            require(
                phase == ("wait-ready" if not stages else "confirm-ready")
                and (not stages or granted)
                and len(stages) <= 1
                and set(request) == {"state", "before", "id"}
                and type(request["before"]) is int
                and type(request["id"]) is str
                and request["id"] != previous_id
                and re.fullmatch("[0-9a-f]{32}", request["id"])
            )
            previous_id = request["id"]
            stages.append(phase)
            at = c.millis()
            if phase == "wait-ready":
                opened, until = window()
                until = min(until, request["before"])
                ok = False
                if until > opened:
                    while True:
                        require(time.monotonic() < finish)
                        ok = gate.ready(opened, until)
                        if ok is not None:
                            break
                        require(time.monotonic() < finish)
                        time.sleep(0.002)
            else:
                ok = gate.confirm()
            ok = ok is True and c.millis() < request["before"]
            require(time.monotonic() < finish)
            granted = ok
            if trace is not None:
                trace.append([phase, at, request["before"], ok, c.millis()])
            raw = c.compact({"ready": request["id"] if ok else False}) + b"\n"
            require(os.write(proc.stdin.fileno(), raw) == len(raw))
        raise ValueError("Extra confirmation")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()

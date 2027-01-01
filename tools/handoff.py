"""Pause one guest-cart trial until the local notification owner can accept it."""

import argparse
import http.client
import os
import secrets
import select
import sys
import time
from pathlib import Path

from tools import packing as p
from tools.bell import c, memory, require

FORMAT = "offerwatch-handoff-1"
STEPS = {"start": 0, "list": 1, "address": 2, "final": 4}
SEND_MS = 250
HOLD_MS = 15000


def steady():
    return time.monotonic_ns() // 1000000


def begin(folder, policy, stage):
    stamp = c.millis()
    p.b.validate(policy, stamp)
    require(
        stage in STEPS
        and len(policy["watch"]) <= 10
        and stamp < policy["times"][0] * 1000
    )
    folder.mkdir(mode=0o700)
    with memory.exclusive(folder) as fd:
        (folder / "flight").mkdir(mode=0o700)
        memory.save(
            folder,
            fd,
            {
                "format": FORMAT,
                "stage": stage,
                "policy": policy,
                "created": stamp,
                "clock": stamp,
                "index": 0,
                "spent": False,
            },
        )
    return {"state": "armed", "next": policy["times"][0] * 1000}


def current(folder):
    s = memory.current(folder)
    require(s["format"] == FORMAT and s["stage"] in STEPS and type(s["spent"]) is bool)
    require(type(s["index"]) is int and 0 <= s["index"] <= len(s["policy"]["times"]))
    return s


def due(state, now):
    policy = state["policy"]
    if (
        state["spent"]
        or state["index"] == len(policy["times"])
        or now + policy["lead"] * 1000 > policy["until"] * 1000
    ):
        return None
    return policy["times"][state["index"]] * 1000


def stop(folder):
    with memory.exclusive(folder) as fd:
        current(folder)
        memory.save(folder, fd, {"stopped": True})
    return {"state": "stopped", "hide": [1], "alerts": [], "next": None}


def pending(folder):
    with memory.exclusive(folder):
        s = current(folder)
        now = c.millis()
        require(s["created"] <= s["clock"] <= now)
        return {"next": due(s, now)}


class Denied(Exception):
    """The owner declined or was no longer ready."""


def pipe(request, check):
    """Two short replies from a trusted local owner, never from the seller."""
    print(c.compact(request).decode(), flush=True)
    buf = bytearray()
    while len(buf) < 256:
        remaining = request["before"] - check()
        if remaining <= 0:
            return False
        if not select.select([sys.stdin], [], [], min(0.1, remaining / 1000))[0]:
            continue
        incoming = os.read(sys.stdin.fileno(), 256 - len(buf))
        if not incoming:
            return False
        buf.extend(incoming)
        if b"\n" in buf:
            return buf.endswith(b"\n") and memory.parse(bytes(buf)) == {
                "ready": request["id"]
            }
    return False


class Gated(p.wire.HTTPS):
    """Wrap Select transport. Reuse all quote checks on both sides of the pause."""

    def __init__(self, transport, position, admit, check):
        self.transport = transport
        self.traffic = transport.traffic
        self.position = position
        self.admit = admit
        self.check = check

    def gate(self):
        if len(self.traffic) == self.position:
            self.admit()
        self.check()

    def __call__(self, path, token=None, payload=None):
        self.gate()
        return self.transport(path, token, payload)

    def again(self, key):
        self.gate()
        reply = self.transport.again(key)
        self.returned = steady()
        return reply


def evaluate(
    transport, policy, created, position, admit, check, spend, mode="cart", lab=False
):
    fetch = Gated(transport, position, admit, check)
    rows = p.collect(fetch, policy, mode, lab)
    choices = p.candidates(rows, policy, created, check())
    if not choices:
        return {"state": "empty"}
    spend()
    result = p.trial(fetch, policy, mode, rows, created, check, choices)
    if result["state"] == "checked":
        result["returned"] = fetch.returned
    return result


def tick(folder, owner=pipe, factory=p.wire.HTTPS):
    with memory.exclusive(folder / "flight"):
        return _attempt(folder, owner, factory)


def _attempt(folder, owner, factory):
    with memory.exclusive(folder) as fd:
        state = current(folder)
        policy = state["policy"]
        start = c.millis()
        mono = steady()
        require(state["created"] <= state["clock"] <= start)
        next_at = due(state, start)
        if next_at is None or start < next_at:
            return {
                "state": "done" if next_at is None else "wait",
                "next": next_at,
                "alerts": [],
                "hide": [],
            }
        p.b.validate(policy, start)
        require(len(policy["watch"]) <= 10)
        state.update(clock=start, index=sum(t * 1000 <= start for t in policy["times"]))
        memory.save(folder, fd, state)
    margin = policy["lead"] * 1000
    last = min(start + p.n.AGE, policy["until"] * 1000 - margin + 1)
    wall, elapsed = start, 0

    def guard():
        nonlocal wall, elapsed
        require(state == current(folder))
        now = c.millis()
        delta = steady() - mono
        require(wall <= now < last and elapsed <= delta < p.n.AGE)
        require(abs(now - start - delta) <= p.n.SKEW)
        wall, elapsed = now, delta
        return now

    def check():
        with memory.exclusive(folder):
            return guard()

    def spend():
        with memory.exclusive(folder) as fd:
            state.update(clock=guard(), spent=True)
            memory.save(folder, fd, state)

    def ask(kind, before):
        now = check()
        ends = min(before, last)
        time_left = elapsed + ends - now
        request = {"state": kind, "id": secrets.token_hex(16), "before": ends}
        if (
            now >= ends
            or owner(request, check) is not True
            or check() >= ends
            or elapsed >= time_left
        ):
            raise Denied

    def admit():
        ask("wait-ready", check() + HOLD_MS)

    def quiet(why):
        return {"state": why, "next": due(state, check()), "alerts": [], "hide": []}

    try:
        transport = factory(policy["origin"])
        result = evaluate(
            transport,
            policy,
            state["created"],
            STEPS[state["stage"]],
            admit,
            check,
            spend,
        )
        if result["state"] != "checked":
            return quiet(result["state"])
        proof = result["proof"]
        checked = result["checked"]
        end = min(proof["end"] * 1000, policy["until"] * 1000)
        # Total deadline includes the local owner's last round trip, even if
        # the guest response sat in a pipe while the process was descheduled.
        send_by = min(end - margin, transport.traffic[-1][1] + SEND_MS, last - 1)
        left = result["returned"] + SEND_MS - (mono + elapsed)
        if (
            not 0 <= left <= SEND_MS
            or checked > send_by
            or not p.n.recent(proof, checked)
        ):
            return quiet("short")
        ask("confirm-ready", min(send_by, wall + left) + 1)
        with memory.exclusive(folder):
            now = guard()
            left = result["returned"] + SEND_MS - (mono + elapsed)
            require(0 <= left <= SEND_MS and now <= send_by and p.n.recent(proof, now))
            expires = min(end - p.n.SKEW, checked + p.n.AGE)
            alert = {
                "number": 1,
                "sku": proof["sku"],
                "total": result["values"][-1],
                "checked": checked,
                "show_by": min(send_by, now + left),
                "hide_by": min(expires - p.n.k.GUARD, checked + p.n.k.DISPLAY),
                "expires": expires,
            }
            return {"state": "checked", "next": None, "alerts": [alert], "hide": []}
    except Denied:
        return quiet("not-ready")


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for op in ("begin", "tick", "stop", "pending"):
        cmd = sub.add_parser(op, allow_abbrev=False)
        cmd.add_argument("folder", type=Path)
        if op == "begin":
            cmd.add_argument("--guest-cart", action="store_true", required=True)
            cmd.add_argument("--share-list", action="store_true", required=True)
            cmd.add_argument("--stage", choices=tuple(STEPS), required=True)
    args = cli.parse_args()
    try:
        if args.action == "demo":
            from tools.handoff_demo import demo

            out = demo()
        else:
            folder = args.folder.absolute()
            if args.action == "begin":
                out = begin(
                    folder, memory.parse(sys.stdin.buffer.read(65537)), args.stage
                )
            else:
                out = {"pending": pending, "stop": stop, "tick": tick}[args.action](
                    folder
                )
        print(c.compact(out).decode(), flush=True)
    except (
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        RecursionError,
        AttributeError,
        OverflowError,
        OSError,
        http.client.HTTPException,
    ):
        cli.exit(
            2,
            "No confirmed alert. Check permission, time, cart and display readiness.\n",
        )


if __name__ == "__main__":
    main()

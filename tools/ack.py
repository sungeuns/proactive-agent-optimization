"""Bounded handoff of one public Bell observation over a trusted local pipe."""

import argparse
import re
import secrets
import sys
import tempfile
from pathlib import Path

from tools import bell
from tools import revisit as memory
from tools import store_clock as c
from tools.lead_reader import identities, integer, require

FORMAT = "offerwatch-ack-1"
TAG = re.compile("[0-9a-f]{32}")
now = c.millis


def validate(policy, stamp):
    require(set(policy) == {"origin", "product", "until", "interval", "attempts"})
    identities([policy["product"]], 2)
    memory.check_grant(
        {
            "origin": policy["origin"],
            "until": policy["until"],
            "watch": [[*policy["product"], 1]],
        },
        stamp // 1000,
    )
    require(stamp < policy["until"] * 1000 <= stamp + 86400000)
    require(integer(policy["attempts"]) and policy["attempts"] <= 5)
    require(integer(policy["interval"], 2) and policy["interval"] <= 3600)


def handoff(folder, action, data=None, *, role=None, clock=now):
    if action == "start":
        require(role in ("sender", "inbox"))
        validate(data, clock())
        folder.mkdir(mode=0o700)
    with memory.exclusive(folder) as fd:
        stamp = clock()
        if action == "start":
            validate(data, stamp)
            state = {
                "format": FORMAT,
                "role": role,
                "policy": data,
                "started": stamp,
                "packet": None,
                "attempts": 0,
                "last": 0,
                "settled": False,
            }
        else:
            state = memory.current(folder)
            require(state["format"] == FORMAT)
            if action == "stop":
                memory.save(folder, fd, {"stopped": True})
                return {"stopped": True}
            require(
                state["role"] == ("inbox" if action in ("store", "read") else "sender")
            )
            require(state["updated"] <= stamp)
            validate(state["policy"], stamp)
        p, pkt = state["policy"], state["packet"]

        def version(packet, incoming=False):
            require(type(packet) is dict and set(packet) == {"tag", "event"})
            require(type(packet["tag"]) is str and TAG.fullmatch(packet["tag"]))
            v = bell.unpack(
                packet["event"], p["origin"], p["product"], stamp, incoming=incoming
            )
            require(v >= state["started"])
            return v

        old = version(pkt, True) if pkt else 0
        active = pkt and stamp < pkt["event"]["expires"]
        result = None
        if action == "start":
            result = {"active": role}
        elif action in ("queue", "store"):
            packet = (
                data
                if action == "store"
                else {"event": data, "tag": secrets.token_hex(16)}
            )
            new = version(packet)
            require(new >= old)
            if new == old:
                require(packet["event"] == pkt["event"])
                if action == "store":
                    require(packet == pkt)
            else:
                require(not pkt or pkt["tag"] != packet["tag"])
                state.update(packet=packet, attempts=0, last=0, settled=False)
            if action == "store":
                result = {"stored": packet["tag"]}
        elif action == "ack":
            require(active and state["attempts"] > 0 and data == {"stored": pkt["tag"]})
            state["settled"] = True
        elif action == "next":
            if (
                active
                and not state["settled"]
                and state["attempts"] < p["attempts"]
                and (not state["last"] or stamp - state["last"] >= p["interval"] * 1000)
            ):
                state["last"] = stamp
                state["attempts"] += 1
                result = pkt
        elif action == "read":
            if active:
                result = pkt["event"]
        else:
            raise ValueError
        # Persist the high-water mark even for a silent expired read. Retrying
        # an identical store fsyncs again if the previous directory sync failed.
        state["updated"] = stamp
        memory.save(folder, fd, state)
        end = clock()
        require(stamp <= end < p["until"] * 1000)
        if result and action in ("store", "next", "read"):
            require(end < state["packet"]["event"]["expires"])
        return result


def demo():
    report = {}
    p = {
        "origin": c.LAB,
        "product": [11, "LEAD-B"],
        "until": 1900000100,
        "attempts": 3,
        "interval": 2,
    }
    for mode in ("clean", "drop_event", "drop_reply", "offline"):
        with tempfile.TemporaryDirectory() as name:
            src, dst = Path(name) / "sender", Path(name) / "inbox"
            t = 1900000000000

            def step(folder, action, data=None):
                return handoff(folder, action, data, role=folder.name, clock=lambda: t)  # noqa: B023

            step(src, "start", p)
            step(dst, "start", p)
            sent = receipts = reads = 0
            for i, total in enumerate((103300, 100000, 102200, 100000, 102200)):
                t += 1000
                event = {
                    "origin": p["origin"],
                    "product": p["product"],
                    "ready": t,
                    "expires": t + 75000,
                    "total": total,
                }
                step(src, "queue", event)
                for attempt in range(3):
                    packet = step(src, "next")
                    t += 2000
                    if not packet:
                        continue
                    sent += 1
                    if mode == "offline" or (
                        mode == "drop_event" and i in (1, 2) and not attempt
                    ):
                        continue
                    answer = step(dst, "store", packet)
                    receipts += 1
                    if mode == "drop_reply" and i == 1 and not attempt:
                        continue
                    step(src, "ack", answer)
                reads += step(dst, "read") == event
            report[mode] = {"sent": sent, "receipts": receipts, "read_versions": reads}
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for name in ("start", "stop", "queue", "store", "next", "ack", "read"):
        parser = sub.add_parser(name, allow_abbrev=False)
        parser.add_argument("folder", type=Path)
        if name == "start":
            group = parser.add_mutually_exclusive_group(required=True)
            for role in ("sender", "inbox"):
                group.add_argument(
                    "--" + role, dest="role", action="store_const", const=role
                )
    a = cli.parse_args()
    try:
        if a.action == "demo":
            out = demo()
        else:
            data = None
            if a.action in ("start", "queue", "store", "ack"):
                raw = sys.stdin.buffer.read(bell.MAX_LINE + 1)
                require(
                    len(raw) <= bell.MAX_LINE
                    and raw.endswith(b"\n")
                    and raw.count(b"\n") == 1
                )
                data = memory.parse(raw)
            out = handoff(
                a.folder.absolute(), a.action, data, role=getattr(a, "role", None)
            )
        if out:
            print(c.compact(out).decode(), flush=True)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        AttributeError,
        RecursionError,
    ):
        cli.exit(2, "Check local role, input, time and storage.\n")


if __name__ == "__main__":
    main()

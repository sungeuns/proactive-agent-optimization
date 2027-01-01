"""Bounded Linux recheck loop. Its only output is a request to verify again."""

import argparse
import ctypes
import json
import os
import runpy
import select
import struct
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_rechecktime_agent as agent
else:
    agent = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("agent.py"))))

MS = 1_000_000
EVENT = struct.Struct("iIII")
# Parent directory watch survives replacing the file with a new inode.
WRITES = 0x004 | 0x008 | 0x040 | 0x080 | 0x200
PARENT_LOST = 0x400 | 0x800 | 0x2000 | 0x8000
OVERFLOW = 0x4000
POLICIES = ("hybrid", "timer", "changes", "poll")


def watch(folder, stack):
    api = ctypes.CDLL(None, use_errno=True)
    api.inotify_init1.argtypes = [ctypes.c_int]
    api.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
    fd = api.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify")
    stack.callback(os.close, fd)
    if api.inotify_add_watch(fd, os.fsencode(folder), WRITES | 0x400 | 0x800) < 0:
        raise OSError(ctypes.get_errno(), "watch")
    return fd


def changed(raw, name):
    offset = 0
    found = False
    while offset < len(raw):
        _, mask, _, size = EVENT.unpack_from(raw, offset)
        offset += EVENT.size
        if mask & PARENT_LOST or offset + size > len(raw):
            raise OSError("watch lost")
        if mask & OVERFLOW or raw[offset : offset + size].partition(b"\0")[0] == name:
            found = True
        offset += size
    return found


def schedule(doc, now, seen, merge=0, *, stop_at=None):
    """Validate the entire watch file, then choose the next absolute time."""
    due = {x["sku"] for x in agent.due(doc, now)}
    agent.review.integer(merge, 0, 60000)
    pending = []
    active = {}
    for row in doc["watches"]:
        key = row["sku"]
        when = row["hint"]["reviewAt"]
        if row["state"] != "active" or when is None:
            continue
        until = row["until"] - row["cost"]
        start = max(row["receivedAt"], when)
        if max(start, now) >= until:
            continue
        ticket = (row["receivedAt"], when, row["until"], row["cost"])
        active[key] = ticket
        if seen.get(key) != ticket:
            pending.append((start, key, until))
    pending.sort()
    kept = {k: v for k, v in seen.items() if active.get(k) == v}
    if not pending:
        return [], None, kept

    # Never extend the first review by more than merge or spend its last 100ms.
    def next_time(group):
        target = group[0][0]
        cap = target + merge
        if stop_at is not None:
            cap = min(cap, stop_at - 101)
        for at, _, end in group:
            if at > cap:
                break
            target = at
            cap = min(cap, end - 101)
        return target

    target = next_time(pending)
    if target > now:
        return [], target, kept
    fresh = sorted(k for _, k, _ in pending if k in due)
    kept.update({k: active[k] for k in fresh})
    later = [x for x in pending if x[0] > now]
    target = next_time(later) if later else None
    return [{"sku": k} for k in fresh], target, kept


def checked(path, seen, merge, stats, stop):
    def read():
        stats["reads"] += 1
        return agent.snapshot(path)

    raw = read()
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=agent.unique)
    start = agent.clock()
    limit = start + (stop - ticks())
    result = schedule(doc, start, seen, merge, stop_at=limit)
    agent.need(raw == read())
    end = agent.clock()
    agent.need(end >= start)
    return result if end == start else schedule(doc, end, seen, merge, stop_at=limit)


def ticks():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME) // MS


def run(path, *, limit=60000, guard=30000, merge=0, policy="hybrid", emit):
    agent.review.integer(limit, 1, 86400000)
    agent.review.integer(guard, 50, 3600000)
    agent.review.integer(merge, 0, 60000)
    agent.need(policy in POLICIES)
    path = Path(path).absolute()
    name = os.fsencode(path.name)
    stats = {
        "scans": 0,
        "reads": 0,
        "timer": 0,
        "changes": 0,
        "guard": 0,
        "wakes": 0,
        "groups": 0,
        "items": 0,
        "holds": 0,
    }
    with ExitStack() as stack:
        poll = select.poll()
        fd = None
        if policy in ("hybrid", "changes"):
            fd = watch(path.parent, stack)
            poll.register(fd, select.POLLIN)
        timer = None
        if hasattr(os, "timerfd_create"):
            timer = os.timerfd_create(time.CLOCK_BOOTTIME, flags=os.TFD_NONBLOCK)
            stack.callback(os.close, timer)
            poll.register(timer, select.POLLIN)
        start = ticks()
        stop = start + limit
        backup = start + guard
        reason = "initial"
        seen = {}
        holding = False
        while ticks() < stop:
            if reason != "initial":
                stats[reason] += 1
            stats["scans"] += 1
            try:
                items, at, updated = checked(path, seen, merge, stats, stop)
            except (OSError, ValueError, TypeError, OverflowError, RecursionError):
                if not holding:
                    stats["holds"] += 1
                    emit({"state": "hold", "items": []})
                holding = True
                at = None
            else:
                holding = False
                seen = updated
                if items and ticks() < stop:
                    stats["groups"] += 1
                    stats["items"] += len(items)
                    emit({"state": "ready", "items": items})
            current = ticks()
            if current >= backup:
                backup += ((current - backup) // guard + 1) * guard
            when = min(stop, backup)
            reason = "guard"
            if at is not None and policy in ("timer", "hybrid"):
                # Round upward only after converting the wall time to boot time.
                wait_ns = max(0, at * MS - time.time_ns())
                deadline = (
                    time.clock_gettime_ns(time.CLOCK_BOOTTIME) + wait_ns + MS - 1
                ) // MS
                if deadline < when:
                    when = deadline
                    reason = "timer"
            if timer is not None:
                os.timerfd_settime_ns(
                    timer, flags=os.TFD_TIMER_ABSTIME, initial=when * MS
                )
            while ticks() < when:
                events = poll.poll(max(0, when - ticks()))
                stats["wakes"] += 1
                change = False
                for source, mask in events:
                    if mask != select.POLLIN:
                        raise OSError("poll")
                    if source == fd:
                        change = changed(os.read(fd, 65536), name)
                    else:
                        os.read(source, 8)
                if change:
                    reason = "changes"
                    break
    return stats


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("path", type=Path)
    ap.add_argument("--limit-ms", type=int, default=60000)
    ap.add_argument("--guard-ms", type=int, default=30000)
    ap.add_argument("--merge-ms", type=int, default=0)
    ap.add_argument("--policy", choices=POLICIES, default="hybrid")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()

    def emit(value):
        print(json.dumps(value, separators=(",", ":")), flush=True)

    try:
        stats = run(
            a.path,
            limit=a.limit_ms,
            guard=a.guard_ms,
            merge=a.merge_ms,
            policy=a.policy,
            emit=emit,
        )
    except (ValueError, OSError, AttributeError):
        ap.error("Check the Linux watch folder and timing parameters")
    if a.stats:
        print(json.dumps(stats), file=sys.stderr)


if __name__ == "__main__":
    main()

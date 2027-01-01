"""Reschedule the last authorized read after a verified local shop edit."""

import argparse
import http.client
import os
import stat
import sys
import time
from pathlib import Path

from tools import agenda as a
from tools import launch_agent as launch
from tools.shift_watch import Watch

require = a.require
c = a.c
mem = a.memory
FORMAT = "offerwatch-shift-1"
MAX_BYTES = 1024
MONTH = 30 * 86400
RESCAN = 30


def directory(folder):
    require(folder.is_absolute() and folder.resolve(strict=True) == folder)
    st = folder.lstat()
    require(
        stat.S_ISDIR(st.st_mode)
        and stat.S_IMODE(st.st_mode) == 0o700
        and st.st_uid == os.getuid()
    )
    return [st.st_dev, st.st_ino]


def fingerprint(folder, item):
    """A change hint only. The reader still validates both file and directory."""
    try:
        st = (folder / (str(item) + ".json")).lstat()
    except OSError:
        return None
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def read_local(cfg, item):
    folder = Path(cfg["folder"])
    require(directory(folder) == cfg["pin"])
    parent = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.fstat(parent)
        require(
            [st.st_dev, st.st_ino] == cfg["pin"]
            and st.st_uid == os.getuid()
            and stat.S_IMODE(st.st_mode) == 0o700
        )
        fd = os.open(
            str(item) + ".json",
            os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW,
            dir_fd=parent,
        )
        try:
            st = os.fstat(fd)
            require(
                stat.S_ISREG(st.st_mode)
                and stat.S_IMODE(st.st_mode) == 0o600
                and st.st_uid == os.getuid()
                and st.st_nlink == 1
                and 0 < st.st_size <= MAX_BYTES
            )
            raw = os.read(fd, MAX_BYTES + 1)
            require(len(raw) == st.st_size)
            return raw
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def decode(raw, grant, now):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
    item = mem.parse(raw)
    require(
        set(item)
        == {"format", "origin", "product", "sku", "revision", "saved_ms", "start"}
    )
    require(item["format"] == FORMAT and item["origin"] == grant["origin"])
    require(
        a.integer(item["product"])
        and [item["product"], item["sku"]] == grant["item"][:2]
    )
    revision, saved, start = item["revision"], item["saved_ms"], item["start"]
    require(type(revision) is int and 0 < revision < 2**63)
    require(type(saved) is int and 0 < saved <= now <= saved + MONTH * 1000)
    require(
        start is None
        or (a.integer(start) and saved < start * 1000 <= saved + MONTH * 1000)
    )
    return revision, saved, start


def begin(home, grant, folder, moves):
    """Two public reads, one guest cart, an explicitly bounded number of timer changes."""
    require(a.integer(moves, 0) and moves <= 64)
    a.rules(grant, c.millis())
    require(grant["reads"] == 2 and grant["budget"] == 1)
    pin = directory(folder)
    require(not home.is_relative_to(folder) and not folder.is_relative_to(home))
    require(c.millis() + grant["cadence"] * 1000 + a.MINIMUM <= grant["until"] * 1000)
    out = a.begin(home, grant)
    with mem.exclusive(home) as fd:
        s = a.state(home)
        require(s["reads"] == 0)
        s["shift"] = {
            "folder": str(folder),
            "pin": pin,
            "moves": moves,
            "used": 0,
            "revision": 0,
            "saved_ms": 0,
            "start": None,
            "seen": False,
        }
        mem.save(home, fd, s)
    return out


def refresh(home):
    """Adopt a snapshot only after seeing regular price. Do not issue any HTTP here."""
    with mem.exclusive(home / "flight"), mem.exclusive(home) as fd:
        s = a.state(home)
        cfg = s["shift"]
        p = s["policy"]
        now = c.millis()
        require(s["created"] <= s["clock"] <= now)
        if (
            not s["regular"]
            or s["sent"]
            or s["spent"]
            or s["reads"] != 1
            or now + a.MINIMUM > p["until"] * 1000
        ):
            return None
        initial = not cfg["seen"]
        if not initial and cfg["used"] >= cfg["moves"]:
            return None
        before = s["next"]

        def result(label):
            return {
                "state": label,
                "at": now,
                "revision": cfg["revision"],
                "start": cfg["start"],
                "used": cfg["used"],
                "next": s["next"],
            }

        try:
            item = p["item"][0]
            folder = Path(cfg["folder"])
            prior = fingerprint(folder, item)
            raw = read_local(cfg, item)
            after = fingerprint(folder, item)
            if prior != after:
                raw = read_local(cfg, item)
                require(fingerprint(folder, item) == after)
            now = c.millis()
            require(now >= s["clock"])
            rev, saved, start = decode(raw, p, now)
        except (OSError, ValueError, RecursionError, OverflowError):
            if initial:
                cfg["seen"] = True
                mem.save(home, fd, s)
                return result("no_schedule")
            return None
        if rev <= cfg["revision"] or saved < cfg["saved_ms"]:
            return None
        # A stale launch which predates the first observation cannot spend the remaining check.
        fallback = a.plan(p, s["scanned"], 1, None)
        if (
            start is None
            or start * 1000 <= s["scanned"]
            or start * 1000 + a.n.SKEW + a.MINIMUM > p["until"] * 1000
        ):
            target = fallback
        else:
            target = a.plan(p, s["scanned"], 1, start)
        if target is None:
            return None
        cfg.update(seen=True, revision=rev, saved_ms=saved, start=start)
        if before != target and not initial:
            cfg["used"] += 1
        s.update(clock=now, next=target)
        mem.save(home, fd, s)
        return result(
            "initial"
            if initial
            else "unchanged"
            if before == target
            else "fallback"
            if start is None
            else "moved"
        )


def serve(home, factory=c.HTTPS, *, once=False, watcher=Watch, trace=False):
    """Run locally until completion or run a single tick for a separately owned host timer."""
    changes, checks = [], []
    scans = 0

    def answer(res):
        data = {
            k: res[k] for k in ("state", "next", "alerts", "hide", "spent", "reads")
        }
        return (
            data | {"changes": changes, "checks": checks, "scans": scans}
            if trace
            else data
        )

    def update():
        nonlocal scans
        item = refresh(home)
        scans += 1
        if trace and item is not None and len(changes) < 128:
            changes.append(item)

    with mem.exclusive(home):
        state = a.state(home)
        cfg = state["shift"]
        folder = Path(cfg["folder"])
        require(directory(folder) == cfg["pin"])
        product = state["policy"]["item"][0]
    with watcher(folder) as events:
        # On restart read the current file even if no event survived.
        seen = fingerprint(folder, product)
        dirty = True
        rescan = 0
        while True:
            if dirty or time.monotonic() >= rescan:
                update()
                rescan = time.monotonic() + RESCAN
            due = a.pending(home)
            if not once and due is not None and due > c.millis():
                changed = events.wait(min(1.0, max(0, (due - c.millis()) / 1000)))
                current = fingerprint(folder, product)
                dirty = changed is None or product in changed or current != seen
                seen = current
                continue
            # Reconcile once more before a due read, including an update coalesced with timeout.
            if due is not None and due <= c.millis():
                update()
            res = launch.tick(home, factory=factory)
            if res["state"] != "wait" and trace:
                checks.append(res)
            if res["alerts"] or res["next"] is None:
                return answer(res)
            update()
            res["next"] = a.pending(home)
            if once or res["next"] is None:
                return answer(res)
            dirty = False


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("demo")
    for name in ("begin", "tick", "run", "pending", "stop"):
        p = sub.add_parser(name, allow_abbrev=False)
        p.add_argument("folder", type=Path)
        if name == "begin":
            p.add_argument("--guest-cart", action="store_true", required=True)
            p.add_argument("--recheck", action="store_true", required=True)
            p.add_argument("--shop", type=Path, required=True)
            p.add_argument("--moves", type=int, required=True)
        if name in ("run", "tick"):
            p.add_argument(
                "--lab", nargs=4, metavar=("PUBLIC", "CA", "PRIVATE", "CERT")
            )
    args = cli.parse_args()
    try:
        if args.command == "demo":
            from tools.shift_demo import demo

            result = demo()
        else:
            home = args.folder.absolute()
            if args.command == "begin":
                raw = sys.stdin.buffer.read(8193)
                require(len(raw) <= 8192)
                result = begin(home, mem.parse(raw), args.shop.absolute(), args.moves)
            elif args.command == "stop":
                result = a.stop(home)
            elif args.command == "pending":
                result = {"next": a.pending(home)}
            elif args.lab:
                require(a.state(home)["policy"]["origin"] == c.LAB)
                net = iter((int(args.lab[i]), args.lab[i + 1]) for i in (0, 0, 2))
                if a.state(home)["reads"]:
                    next(net)
                result = serve(
                    home,
                    lambda o: c.HTTPS(o, next(net)),
                    once=args.command == "tick",
                    trace=True,
                )
            else:
                result = serve(home, once=args.command == "tick")
        print(c.compact(result).decode())
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        AttributeError,
        RecursionError,
        http.client.HTTPException,
    ):
        cli.exit(
            2,
            "No verified alert. Check the local shop, time, permissions and remaining reads.\n",
        )


if __name__ == "__main__":
    main()

"""Local experiment. Recover missing change notices from a trusted public mirror."""

import sqlite3
import stat
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path

from tools import offerwatch_catch_wake as wake

wire, source, device = wake.wire, wake.source, wake.device
need, millis, now = wake.need, wake.millis, time.monotonic
INTERVAL = 0.3


class Guard:
    """A changed file can trigger a read. Only a validated snapshot reaches Wake."""

    def __init__(self, series, public, client=None):
        need(client is None or client.series == series)
        self.series = series
        self.path = public
        self.client = client
        self.seen = None
        self.stats = {"probes": 0, "direct": 0, "changes": 0}
        self.due = now()

    def signature(self):
        info = self.path.lstat()
        need(
            stat.S_ISREG(info.st_mode) and 0 < info.st_size <= wake.ring.follow.MAX_FILE
        )
        self.stats["probes"] += 1
        return (
            info.st_dev,
            info.st_ino,
            info.st_mtime_ns,
            info.st_ctime_ns,
            info.st_size,
        )

    def wait(self, until):
        while now() < until:
            deadline = min(until, self.due)
            if self.client is None:
                time.sleep(max(0, deadline - now()))
            elif self.client.wait(deadline):
                return True
            if now() >= self.due:
                self.due = now() + INTERVAL
                if self.signature() != self.seen:
                    self.stats["changes"] += 1
                    return True
        return False

    def pair(self, until, previous=None):
        before = self.signature()
        if self.client is None:
            raw = source.load(self.path)
            self.stats["direct"] += 1
            meta = source.metadata(raw, self.series)
            card = wake.encode(meta).decode("ascii")
            result = None if previous == card else (card, meta["end"], raw)
        else:
            result = self.client.pair(until, previous)
        if before != self.signature():
            raise wire.Refresh
        if now() >= until:
            raise TimeoutError
        self.seen = before
        if self.due < now():
            self.due = now() + INTERVAL
        return result


def session(guard, pending, until, report):
    """Preserve completed watches, but refresh a stale batch before the next claim."""
    latest = snap = None
    due = now()
    while pending and now() < until:
        if now() < due:
            guard.wait(min(due, until))
        if now() >= until:
            break
        pair = guard.pair(min(until, now() + wake.IO_TIMEOUT), latest)
        due = now() + wake.RECONCILE
        if pair is not None:
            latest, end, raw = pair
            snap = wake.Snapshot(guard.series, end, raw)
        need(snap is not None)
        for index, path in list(pending.items()):
            if now() >= until:
                return
            if guard.signature() != guard.seen:
                raise wire.Refresh
            try:
                result = wake.consume(path, snap)
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                sqlite3.Error,
                RecursionError,
                OverflowError,
            ):
                result = wake.view("hold")
            status = result["status"]
            if status == "armed":
                due = min(due, now() + max(0.02, 1 - millis() % 1000 / 1000))
            if status not in ("armed", "waiting", "too_late"):
                del pending[index]
                report(result | {"index": index})
        if pair is not None:
            report({"status": "synced", "remaining": len(pending), "end": snap.end})


def listen(series, path, seconds, devices, direct=False, report=wake.emit, app=None):
    wake.name(series, wake.SERIES)
    wake.positive(seconds, 86400)
    need(1 <= len(devices) <= wake.MAX_WATCHES)
    public = Path(path).absolute()
    files = [Path(file).absolute() for file in devices]
    need(public.resolve() == public and len(set(files + [public])) == len(files) + 1)
    for file in files:
        wake.ring.follow.inbox.private(file)
    pending = dict(enumerate(files))
    until = now() + seconds
    retries = 0
    while pending and now() < until:
        context = (
            nullcontext()
            if direct
            else wire.connect(
                series, public, min(until, now() + wake.IO_TIMEOUT), app=app
            )
        )
        try:
            with context as client:
                session(Guard(series, public, client), pending, until, report)
                break
        except (wire.Refresh, EOFError, TimeoutError, BrokenPipeError):
            if now() >= until:
                break
            if not retries:
                report(wake.view("retry"))
            retries += 1
            time.sleep(min(INTERVAL, max(0, until - now())))
    if pending:
        report({"status": "paused", "remaining": len(pending)})


def demo(app=None):
    """Discard real updates, retaining a readable file. No notification is sent."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        public, db, other = root / "prices", root / "active", root / "optout"
        series = "Shop"
        watch = {
            "sku": "BOOK",
            "series": series,
            "cap": 100000,
            "stop": millis() // 1000 + 60,
        }
        for file in (db, other):
            device.handle(file, ["arm", millis()], watch)

        def publish(total):
            time.sleep((1040 - millis() % 1000) / 1000)
            return wake.post(series, public, {"BOOK": total})["observed_ms"]

        publish(99000)
        events = []
        with wire.connect(series, public, now() + 4, app=app) as client:
            guard = Guard(series, public, client)
            original = client.wait

            def discard(deadline):
                while original(deadline):
                    pass
                return False

            client.wait = discard

            def observe(event):
                events.append(event)
                if event["status"] == "synced" and len(events) == 1:
                    publish(120000)
                elif event["status"] == "synced" and len(events) == 2:
                    device.handle(other, ["withdraw"])
                    publish(99000)

            session(guard, {0: db, 1: other}, now() + 6, observe)
            results = {
                item["index"]: item["status"] for item in events if "index" in item
            }
            return {
                "status": "demo",
                "synthetic": True,
                "ignored_notices": client.stats["signals"],
                "file_changes": guard.stats["changes"],
                "active": results.get(0, "paused"),
                "optout": results.get(1, "paused"),
                "displayed": False,
            }


def run():
    try:
        args = sys.argv[1:]
        if args == ["demo"]:
            wake.emit(demo())
        elif args[:1] in (["scout"], ["local"]):
            mode, series, public, seconds, *watches = args
            listen(series, public, device.number(seconds), watches, mode == "local")
        else:
            wake.run()
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
        EOFError,
        TimeoutError,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()

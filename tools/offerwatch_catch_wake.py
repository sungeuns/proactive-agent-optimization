"""Local pilot. One public subscription, separate private, one-use device watches."""

import fcntl
import os
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_finish as device
from tools import offerwatch_catch_finish_mcp as source
from tools import offerwatch_catch_wake_client as wire
from tools.lantern_latch_pulse_gap_window_overlap_run import (
    SERIES,
    begin,
    connect,
    decode,
    encode,
    name,
    need,
    positive,
    view,
)

ring = device.ring
MAX_WATCHES = 128
RECONCILE = 5
IO_TIMEOUT = 4


def millis():
    return time.time_ns() // 1_000_000


def emit(value):
    sys.stdout.buffer.write(encode(value) + b"\n")
    sys.stdout.buffer.flush()


class Snapshot:
    """A precise prefix witness shared by the local watches for this one revision."""

    def __init__(self, series, end, raw):
        positive(end)
        need(type(raw) is bytes and 0 < len(raw) <= ring.follow.MAX_FILE)
        self.series = series
        self.end = end
        self.rows = []
        self.prefix = [(0, "")]
        size = 0
        chain = ""
        for at, line, _ in ring.follow.journal(raw, series, end):
            chain = ring.chain(chain, line)
            size += len(line) + 1
            self.rows.append((at, line.decode("ascii")))
            self.prefix.append((size, chain))


def post(series, file, prices):
    """Append a complete, locally observed snapshot. Reject a second write in a second."""
    name(series, SERIES)
    ring.pages.snapshot(prices)
    path = Path(file).absolute()
    need(path.resolve() == path)
    before = b""
    tables = []
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.exists():
            before = source.load(path)
            latest = source.metadata(before, series)
            need(latest["lines"] < ring.follow.MAX_LINES)
            totals = {}
            for _, _, edits in ring.follow.journal(before, series, latest["end"]):
                ring.apply(totals, edits)
            tables.append([latest["end"], totals])
        now = millis()
        tables.append([now // 1000, prices])
        line = ring.pages.publish(series, tables)
        body = before + line + b"\n"
        need(len(body) <= ring.follow.MAX_FILE)
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            new = Path(temp) / "public"
            with new.open("xb") as target:
                os.fchmod(target.fileno(), 0o600)
                target.write(body)
                target.flush()
                os.fsync(target.fileno())
            if before:
                need(source.load(path) == before)
                os.replace(new, path)
            else:
                os.link(new, path)
            os.fsync(directory)
        return {
            "status": "posted",
            "end": now // 1000,
            "observed_ms": now,
            "bytes": len(body),
        }
    finally:
        os.close(directory)


def advance(old, snap, now):
    """Catch up under one transaction. Intermediate drops cannot issue a claim."""
    device.ms(now)
    if "closed" in old:
        return old, view(old["closed"])
    need(now >= old["clock"] and now // 1000 >= snap.end)
    if "active" not in old and "armed" not in old:
        # Finish deliberately erases the complete prefix after authorizing a
        # checkout. A newly opened subscription cannot prove that prefix,
        # even if the final row matches. Never transfer the pending authority.
        need(old["watch"]["series"] == snap.series)
        return device.close("changed")
    skip = 0
    if "active" in old:
        active = old["active"]
        user = active["reader"]["inner"]["user"]
        need(user["series"] == snap.series)
        skip = active["count"]
        if skip > len(snap.rows) or snap.prefix[skip] != (
            active["size"],
            active["chain"],
        ):
            return device.close("conflict")
        if active["claimed"] is not None:
            if skip != len(snap.rows):
                return device.close("changed")
            return device.step(old, ["status", now])
    else:
        need(old["watch"]["series"] == snap.series)
    state = old
    if skip == len(snap.rows):
        return device.step(old, ["status", now])
    for at, line in snap.rows[skip:]:
        armed = state.get("armed")
        cursor = at if armed is not None else snap.end
        state, result = device.step(state, ["hint", now, cursor, line])
        if "closed" in state or "armed" in state:
            return state, result
        if armed is not None:
            # An enrolled watch can precede the first listing. Preserve its
            # real consent boundary, never count an absent SKU as a price.
            inner = state["active"]["reader"]["inner"]
            inner.setdefault("start", (armed + 999) // 1000)
    need(result["status"] in ("waiting", "ready"))
    return state, result


def consume(path, snap, clock=millis):
    """Only a fresh crossing can spend the claim. Commit first, then tell the host."""
    path = Path(path).absolute()
    ring.follow.inbox.private(path)
    with closing(connect(path)) as db, db:
        db.execute("PRAGMA busy_timeout=200")
        begin(db)
        rows = db.execute(
            "SELECT version,CASE WHEN length(state)<=? THEN state END FROM device LIMIT 2",
            (device.LIMIT,),
        ).fetchall()
        need(len(rows) == 1 and rows[0][0] == device.VERSION)
        raw = rows[0][1]
        need(type(raw) is bytes)
        prior = decode(raw)
        need(device.pack(prior) == raw)
        state, result = advance(prior, snap, clock())
        if result["status"] == "ready":
            now = clock()
            need(now >= state["clock"])
            inner = state["active"]["reader"]["inner"]
            ticket = inner["pending"]
            # No seller or sale timestamp in Pages. The earliest possible
            # save in its final second gives the conservative upper bound.
            cutoff = (
                min(
                    snap.end * 1000 + device.WINDOW,
                    inner["user"]["stop"] * 1000,
                    (ticket["over_at"] + device.AGE) * 1000,
                )
                - device.RESERVE
            )
            if now < cutoff:
                state, result = device.step(state, ["claim", now, snap.end])
                need(result == view("fetch"))
                result.update(end=snap.end, claimed_ms=now)
            else:
                result = view("too_late")
        body = device.pack(state)
        if raw != body:
            need(
                db.execute(
                    "UPDATE device SET state=? WHERE version=?", (body, device.VERSION)
                ).rowcount
                == 1
            )
    return result


def session(client, paths, until, report=emit):
    """Resubscription always reads the public journal, even without a notice."""
    last = None
    due = time.monotonic()
    snap = None
    while paths and time.monotonic() < until:
        if time.monotonic() < due:
            client.wait(min(due, until))
        if time.monotonic() >= until:
            return
        pair = client.pair(min(until, time.monotonic() + IO_TIMEOUT), last)
        due = time.monotonic() + RECONCILE
        if pair is not None:
            last, end, raw = pair
            snap = Snapshot(client.series, end, raw)
        need(snap is not None)
        for index, path in list(paths.items()):
            if time.monotonic() >= until:
                return
            try:
                result = consume(path, snap)
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                sqlite3.Error,
                RecursionError,
                OverflowError,
            ):
                result = view("hold")
            status = result["status"]
            if status == "armed":
                due = min(due, time.monotonic() + max(0.02, 1 - millis() % 1000 / 1000))
            if status not in ("armed", "waiting", "too_late"):
                del paths[index]
                report(result | {"index": index})
        if pair is not None:
            report({"status": "synced", "remaining": len(paths), "end": snap.end})


def listen(series, path, seconds, devices, report=emit, app=None):
    """Finite foreground process, no daemon, scheduler, network, or delivery credentials."""
    name(series, SERIES)
    positive(seconds, 86400)
    need(1 <= len(devices) <= MAX_WATCHES)
    public = Path(path).absolute()
    files = [Path(db).absolute() for db in devices]
    need(public.resolve() == public and len(set(files + [public])) == len(files) + 1)
    for file in files:
        ring.follow.inbox.private(file)
    remaining = dict(enumerate(files))
    until = time.monotonic() + seconds
    pause = 0.15
    warned = False
    while remaining and time.monotonic() < until:
        try:
            with wire.connect(
                series, public, min(until, time.monotonic() + IO_TIMEOUT), app=app
            ) as client:
                session(client, remaining, until, report)
                break
        except (wire.Refresh, EOFError, TimeoutError, BrokenPipeError):
            if time.monotonic() >= until:
                break
            if not warned:
                report(view("retry"))
                warned = True
            time.sleep(min(pause, max(0, until - time.monotonic())))
            pause = min(5.0, pause * 2)
    if remaining:
        report({"status": "paused", "remaining": len(remaining)})


def demo(app=None):
    """One live subscriber, a disconnected device and a late joiner on the same data."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        public = root / "public.jsonl"
        online, offline, late = (root / key for key in ("online", "offline", "late"))
        series = "Store"
        watch = {
            "sku": "BOOK",
            "series": series,
            "cap": 100000,
            "stop": millis() // 1000 + 90,
        }
        for db in (online, offline):
            device.handle(db, ["arm", millis()], watch)

        def write(total):
            time.sleep((1025 - millis() % 1000) / 1000)
            return post(series, public, {"BOOK": total, "PEN": 2000})

        def read(client):
            _, end, raw = client.pair(time.monotonic() + IO_TIMEOUT)
            return Snapshot(series, end, raw)

        write(99000)
        with wire.connect(
            series, public, time.monotonic() + IO_TIMEOUT, app
        ) as listener:
            initial = read(listener)
            for db in (online, offline):
                need(consume(db, initial) == view("waiting"))
            write(120000)
            need(listener.wait(time.monotonic() + IO_TIMEOUT))
            need(consume(online, read(listener)) == view("waiting"))
            saved = write(99000)["observed_ms"]
            need(listener.wait(time.monotonic() + IO_TIMEOUT))
            current = read(listener)
            direct = consume(online, current)
            with wire.connect(
                series, public, time.monotonic() + IO_TIMEOUT, app
            ) as resumed:
                cached = read(resumed)
                recovered = consume(offline, cached)
            initial_late = device.handle(
                late,
                [
                    "register",
                    millis(),
                    current.end,
                    source.load(public).decode("ascii"),
                ],
                watch,
            )
            need(initial_late == view("waiting"))
            # The harness models the trusted merchant, device and cart. Real
            # clients must read saved, sale and consent from independent sources.
            sample = view("hold")
            if recovered["status"] == "fetch":
                _, end, raw = listener.pair(time.monotonic() + IO_TIMEOUT)
                need(end == current.end)
                sale = saved + 12000
                request = device.handle(
                    offline,
                    ["verify", millis(), saved, sale, True, raw.decode("ascii")],
                )
                if request["status"] == "checkout":
                    data = {
                        key: request[key]
                        for key in ("request", "series", "saved", "sale")
                    }
                    data.update(
                        consent=True,
                        cart={
                            "sku": "BOOK",
                            "stock": True,
                            "quantity": 1,
                            "currency": "KRW",
                            "unit": 95000,
                            "fee": 4000,
                            "total": 99000,
                            "at": millis(),
                            "end": millis(),
                            "until": sale,
                        },
                    )
                    sample = device.handle(offline, ["finish", millis(), data])
                else:
                    sample = request
            repeat = consume(offline, current)
            return {
                "status": "demo",
                "synthetic_cart": True,
                "updates": listener.stats["signals"],
                "online": direct["status"],
                "resumed": recovered["status"],
                "new_watch": initial_late["status"],
                "result": sample,
                "repeat": repeat["status"],
            }


def command(args):
    if args[:1] == ["mcp"]:
        from tools import offerwatch_catch_wake_mcp as server

        server.run(args[1:])
    elif args == ["demo"]:
        emit(demo())
    elif args[:1] == ["post"]:
        _, series, path = args
        emit(post(series, path, decode(device.read(ring.LIMIT))))
    elif args[:1] == ["enroll"]:
        _, db, cfg = args
        emit(device.command(["arm", db, cfg, str(millis())]))
    elif args[:1] == ["listen"]:
        _, series, path, duration, *devices = args
        listen(series, path, device.number(duration), devices)
    else:
        device.run()


def run():
    try:
        command(sys.argv[1:])
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()

"""Append one complete local WP-CLI observation to a private regional CSV series."""

import fcntl
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path

HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"
APPROVAL = "shop,sku,zone,id"
LIMIT = 2**22
MAX_ROWS = 20_000


def need(value):
    if not value:
        raise ValueError("hold")


def regular(path, private=True):
    info = path.lstat()
    need(
        path == path.resolve(strict=True)
        and stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
    )
    if private:
        need(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600)
    need(0 < info.st_size <= LIMIT)
    return path.read_bytes()


def number(value, low=1, high=10**10):
    need(bool(re.fullmatch(r"0|[1-9][0-9]{0,12}", value)))
    x = int(value)
    need(low <= x < high)
    return x


def approval(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 32768 and raw.endswith(b"\n"))
    header, *lines = raw.decode("ascii").replace("\r\n", "\n")[:-1].split("\n")
    need(header == APPROVAL and 1 <= len(lines) <= 128)
    names, ids = set(), set()
    scope = None
    keys = []
    for line in lines:
        shop, sku, zone, code = line.split(",")
        need(
            all(
                re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}", x) for x in (shop, sku)
            )
        )
        need(re.fullmatch(r"[0-9]{5}", zone))
        scope = scope or (shop, zone)
        need(
            scope == (shop, zone)
            and sku.lower() not in names
            and number(code) not in ids
        )
        names.add(sku.lower())
        ids.add(int(code))
        keys.append((shop, sku, zone))
    return keys


def lines(raw):
    need(type(raw) is bytes and len(raw) <= LIMIT and raw.endswith(b"\n"))
    header, *rows = raw.decode("ascii")[:-1].split("\n")
    need(header == HEADER and 1 <= len(rows) <= MAX_ROWS)
    return rows


def combine(keys, old, packet, at):
    """Require the entire approval set in order. Never use an old row as fresh."""
    earlier = lines(old) if old is not None else []
    current = lines(packet)
    n = len(keys)
    need(
        1 <= n <= 128
        and len(earlier) % n == 0
        and len(current) == n
        and len(earlier) + n <= MAX_ROWS
    )
    history = earlier + current
    last = 0
    for i, line in enumerate(history):
        shop, sku, zone, r, t, unit, fee, ok, end = line.split(",")
        need((shop, sku, zone) == keys[i % n] and number(r) == 1 + i // n)
        t = number(t, 1, 4102444800000)
        end = number(end, 1, 4102444800000)
        number(unit)
        delivery = number(fee, 0)
        need(ok in ("0", "1") and 1000 < end - t <= 30_000)
        if i % n == 0:
            first, rate = t, delivery
            need(t > last)
        need(last <= t <= first + 1000 and delivery == rate)
        if i >= len(earlier):
            need(t <= at and at + 1000 < end)
        last = t
    result = ("\n".join([HEADER, *history]) + "\n").encode()
    need(len(result) <= LIMIT)
    return result


def atomic(path, raw):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(raw)
        tmp.flush()
        os.fsync(tmp.fileno())
    Path(tmp.name).replace(path)


def now():
    return time.time_ns() // 1_000_000


def publish(action, allow, folder, packet):
    need(action in ("start", "next"))
    folder = Path(folder).absolute()
    need(folder.resolve() == folder)
    if action == "start":
        folder.mkdir(mode=0o700)
    meta = folder.lstat()
    need(
        stat.S_ISDIR(meta.st_mode)
        and meta.st_uid == os.getuid()
        and stat.S_IMODE(meta.st_mode) == 0o700
    )
    csv = folder / "current.csv"
    original = folder / "approved.csv"
    lock = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        new = action == "start"
        if not new:
            stored = regular(original)
            approval(stored)
            previous = regular(csv)
            need(previous.startswith((HEADER + "\n").encode("ascii")))
        try:
            raw = regular(Path(allow).absolute(), False)
            keys = approval(raw)
            need(new or stored == raw)
            merged = combine(keys, None if new else previous, packet, now())
            if new:
                atomic(original, raw)
            expires = min(int(x.rsplit(",", 1)[1]) for x in lines(packet))
            need(now() + 1000 < expires)
            atomic(csv, merged)
            os.fsync(lock)
            return len(merged)
        except (ValueError, TypeError, OSError):
            # The receiver must see an invalid source instead of the previous price.
            atomic(csv, b"hold\n")
            os.fsync(lock)
            raise
    finally:
        os.close(lock)


def main(args):
    if len(args) != 3 or args[0] not in ("start", "next"):
        print(
            "start|next APPROVED NEW_OR_EXISTING_DIRECTORY < one.csv", file=sys.stderr
        )
        return 2
    try:
        print(publish(*args, sys.stdin.buffer.read(LIMIT + 1)))
    except (ValueError, TypeError, OSError, RuntimeError):
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

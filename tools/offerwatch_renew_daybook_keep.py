"""Append one UTC store snapshot to a private, eight-calendar-day CSV on Linux."""

import argparse
import fcntl
import json
import os
import secrets
import stat
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path

if __package__:
    from tools import offerwatch_renew_daybook as book
else:
    from importlib.util import module_from_spec, spec_from_file_location

    sibling = Path(__file__).resolve().with_name("prices.py")
    if not sibling.is_file():
        sibling = sibling.with_name("offerwatch_renew_daybook.py")
    spec = spec_from_file_location("daybook_prices", sibling)
    book = module_from_spec(spec)
    spec.loader.exec_module(book)

need = book.need
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@contextmanager
def parent(path, private=False):
    """Pin all path components. Never traverse a symlink or an upward hop."""
    need(path.name and ".." not in path.parts)
    folder = path.parent
    fd = os.open(folder.anchor or ".", DIRECTORY)
    try:
        for part in folder.parts[int(bool(folder.anchor)) :]:
            if private:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        if private:
            s = os.fstat(fd)
            need(s.st_uid == os.getuid() and stat.S_IMODE(s.st_mode) == 0o700)
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def signature(st):
    need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and 0 < st.st_size <= book.LIMIT)
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def check(folder, name, private):
    try:
        st = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        if private:
            return None
        raise
    if private:
        need(st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) == 0o600)
    return signature(st)


def read(folder, name, private=False):
    before = check(folder, name, private)
    if before is None:
        return None, None
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as f:
        need(signature(os.fstat(fd)) == before)
        raw = f.read(book.LIMIT + 1)
        need(len(raw) == before[2] and signature(os.fstat(fd)) == before)
    need(check(folder, name, private) == before)
    return raw, before


def parse(raw):
    scope, days = book.parse(raw)
    # Preserve the original total even for unavailable products.
    lines = (
        raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")[1:]
    )
    rows = {d: [] for d in days}
    for line in lines:
        rows[date.fromisoformat(line[:10]).toordinal()].append(line)
    return scope, {d: sorted(lines) for d, lines in rows.items()}


def merge(previous, daily, day):
    scope, addition = parse(daily)
    today = max(addition)
    need(len(addition) == 1 and date.fromordinal(today).isoformat() == day)
    earlier = {}
    if previous is not None:
        other, earlier = parse(previous)
        need(scope == other and max(earlier) <= today)
        if today in earlier:
            need(earlier[today] == addition[today])
            return previous, False
    earlier.update(addition)
    lines = [line for d in sorted(earlier) if today - 7 <= d for line in earlier[d]]
    result = ("\n".join([book.HEADER, *lines]) + "\n").encode("ascii")
    book.parse(result)
    return result, True


def publish(folder, name, raw, verify):
    tmp = ".daybook-" + secrets.token_hex(16)
    fd = os.open(
        tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder
    )
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(fd, 0o600)
            f.write(raw)
            f.flush()
            os.fsync(fd)
        verify()
        os.replace(tmp, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        os.unlink(tmp, dir_fd=folder)
        raise
    os.fsync(folder)


def keep(archive, source, day):
    archive, source = Path(archive), Path(source)
    with parent(source) as src, parent(archive, True) as out:
        daily, current = read(src, source.name)
        previous, before = read(out, archive.name, True)
        need(before is None or before[:2] != current[:2])
        raw, changed = merge(previous, daily, day)

        def verify():
            need(
                check(src, source.name, False) == current
                and check(out, archive.name, True) == before
            )

        if changed:
            publish(out, archive.name, raw, verify)
        else:
            verify()
    _, data = book.parse(raw)
    return {
        "status": "updated" if changed else "unchanged",
        "asOf": day,
        "days": len(data),
        "rows": sum(map(len, data.values())),
        "sent": 0,
        "orders": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("daily", type=Path)
    parser.add_argument(
        "--day", required=True, help="Expected UTC day in YYYY-MM-DD form"
    )
    args = parser.parse_args()
    try:
        print(
            json.dumps(keep(args.archive, args.daily, args.day), separators=(",", ":"))
        )
        return 0
    except (OSError, ValueError):
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

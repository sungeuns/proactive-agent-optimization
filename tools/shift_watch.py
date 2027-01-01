"""Wake on changes to a local Shift folder. Events are hints, never file data.

Enter before scanning. Read the authorized IDs on entry and whenever wait returns
None. On a set, intersect it with those IDs before reading. Independently check
the directory, file, timestamps and product identity on each read. Bound the
wait by your own deadline and periodically reconcile even on an idle watcher.
"""

import math
import os
import re
import select
import struct
import sys
import time

# linux/inotify.h. Include deletes and moves away so a stale plan can be removed.
_CHILD = 0x04 | 0x08 | 0x40 | 0x80 | 0x100 | 0x200
_SELF = 0x400 | 0x800
_LOST = 0x2000 | 0x4000 | 0x8000
_ONLYDIR = 0x01000000
_DONT_FOLLOW = 0x02000000
_EVENT = struct.Struct("=iIII")
_PRODUCT = re.compile(rb"([1-9][0-9]{0,11})\.json")


def _events(raw):
    """Parse one bounded kernel read. Missing information requires a full scan."""
    ids = set()
    pos = 0
    while pos < len(raw):
        if len(raw) - pos < _EVENT.size:
            return None
        wd, mask, _, length = _EVENT.unpack_from(raw, pos)
        pos += _EVENT.size
        if (
            wd < 0
            or mask & (_SELF | _LOST)
            or not length
            or pos + length > len(raw)
            or raw[pos + length - 1] != 0
        ):
            return None
        name = raw[pos : pos + length].rstrip(b"\x00")
        pos += length
        match = _PRODUCT.fullmatch(name)
        if match and mask & _CHILD:
            ids.add(int(match[1]))
    return ids if raw else None


def _listen(path):
    """Return a nonblocking inotify descriptor or signal unavailability."""
    if sys.platform != "linux":
        raise OSError("inotify unavailable")
    import ctypes as ct

    lib = ct.CDLL(None, use_errno=True)
    init, add = lib.inotify_init1, lib.inotify_add_watch
    init.argtypes = [ct.c_int]
    add.argtypes = [ct.c_int, ct.c_char_p, ct.c_uint32]
    fd = init(os.O_CLOEXEC | os.O_NONBLOCK)
    if fd < 0:
        raise OSError(ct.get_errno(), "inotify init")
    try:
        wd = add(fd, path, _CHILD | _SELF | _ONLYDIR | _DONT_FOLLOW)
        if wd < 0:
            raise OSError(ct.get_errno(), "inotify watch")
    except BaseException:
        os.close(fd)
        raise
    return fd


class Watch:
    """One reader per directory. Use as a context manager on a trusted path."""

    def __init__(self, folder):
        self.path = os.fsencode(folder)
        if not self.path or b"\0" in self.path:
            raise ValueError("Invalid watch path")
        self._open = False
        self._fd = None

    @property
    def native(self):
        return self._fd is not None

    def __enter__(self):
        if self._open:
            raise RuntimeError("Already watching")
        self._open = True
        try:
            self._fd = _listen(self.path)
        except (OSError, ImportError, AttributeError):
            self._fd = None
        return self

    def _fallback(self):
        if self.native:
            fd, self._fd = self._fd, None
            os.close(fd)

    def __exit__(self, *exc):
        self._open = False
        self._fallback()

    def wait(self, timeout):
        """Wait at most timeout seconds. Return changed IDs or None to rescan."""
        if not self._open:
            raise RuntimeError("Open Watch before waiting")
        if not math.isfinite(timeout) or timeout < 0:
            raise ValueError("Invalid timeout")
        if not self.native:
            time.sleep(min(timeout, 0.25))
            return None
        deadline = time.monotonic() + timeout
        try:
            poll = select.poll()
            poll.register(self._fd, select.POLLIN)
            while True:
                ms = math.ceil(min(max(0, deadline - time.monotonic()), 3600) * 1000)
                ready = poll.poll(ms)
                if not ready:
                    if time.monotonic() < deadline:
                        continue
                    return set()
                if ready[0][1] != select.POLLIN:
                    self._fallback()
                    return None
                ids = _events(os.read(self._fd, 65536))
                if ids is None:
                    self._fallback()
                    return None
                if ids or time.monotonic() >= deadline:
                    return ids
        except OSError:
            self._fallback()
            return None

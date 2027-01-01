"""Pixel evidence for synthetic Signal waves on isolated Xvfb/Dunst instances.

Capture reads only the framebuffer owned by each private desktop. No session
bus, desktop address or message text can be specified by a caller.
"""

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Event, Lock

from tools import offerwatch_catch_finish as finish

from . import native_display as native

need = finish.need
TOTAL = 99000
MAX_GAP = 100
KINDS = ("blank", "exact", "wrong", "unknown")


def now():
    return time.time_ns() // 1_000_000


def _show(screen, sku, *, wrong=False):
    import dbus

    screen.check()
    return int(
        screen.notify.Notify(
            "OfferWatch",
            dbus.UInt32(0),
            "",
            "OfferWatch   /   " + sku,
            "배송비 포함 99,001원" if wrong else "배송비 포함 99,000원",
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(finish.VISIBLE),
            timeout=2,
        )
    )


def _calibrate(screen, sku, keep=False):
    blank = screen.stable()
    templates = {blank: "blank"}
    images = {"blank": screen.pixels()} if keep else {}
    for kind in ("exact", "wrong", "exact"):
        ref = _show(screen, sku, wrong=kind == "wrong")
        key = screen.stable(blank)
        need(templates.setdefault(key, kind) == kind)
        if keep:
            images[kind] = screen.pixels()
        screen.close(ref)
        need(screen.stable(key) == blank)
    need(len(templates) == 3)
    return templates, images


def _runs(frames):
    """Group equal states and retain every interval and every inter-sample delay."""
    groups = []
    end = 0
    for start, state, stop in frames:
        if not groups or groups[-1][1] != state:
            groups.append([start, state, [stop - start]])
        else:
            groups[-1][2].extend((start - end, stop - start))
        end = stop
    return groups


def _expand(trace):
    need(type(trace) is list)
    previous = None
    for segment in trace:
        need(type(segment) is list)
        start, state, offsets = segment
        need(state in KINDS and state != previous)
        need(type(start) is int and start > 0)
        need(type(offsets) is list and len(offsets) % 2 == 1)
        need(all(type(n) is int and n >= 0 for n in offsets))
        previous = state
        stop = start
        for index in range(0, len(offsets), 2):
            if index:
                start = stop + offsets[index - 1]
            stop = start + offsets[index]
            yield start, state, stop


def _summary(trace):
    first = last = clear = previous = end = begin = None
    gap = unknown = wrong = runs = samples = longest = 0
    visible = False
    for start, state, stop in _expand(trace):
        samples += 1
        need(end is None or start >= end)
        gap = max(gap, stop - (start if previous is None else previous))
        previous, end = start, stop
        if state == "unknown":
            unknown += 1
            begin = None
        elif state == "blank":
            if visible:
                clear = stop
                visible = False
            begin = None
        else:
            if not visible:
                runs += 1
                visible = True
                clear = None
            if state == "wrong":
                wrong += 1
                begin = None
            else:
                if first is None:
                    first = stop
                if begin is None:
                    begin = stop
                last = start
                longest = max(longest, last - begin)
    need(samples > 0)
    return {
        "first": first,
        "last": last,
        "clear": clear,
        "samples": samples,
        "gap": gap,
        "runs": runs,
        "unknown": unknown,
        "wrong": wrong,
        "ms": longest,
    }


def grade(row, saved_ms, until_ms):
    """Require full coverage, a single correct appearance and conservative timing."""
    trace, sends = row["trace"], row["sends"]
    expected = _summary(trace)
    need(type(sends) is list and all(type(item) is list for item in sends))
    need(all(type(row[k]) is type(value) for k, value in expected.items()))
    need(row == {**expected, "trace": trace, "sends": sends})
    need(type(saved_ms) is int and type(until_ms) is int and 0 < saved_ms < until_ms)
    for begin, identifier, end in sends:
        need(type(identifier) is int and 0 < identifier < 2**32)
        need(type(begin) is int and type(end) is int and 0 < begin <= end)
    limit = min(saved_ms + 5000, until_ms)
    tail = trace[-1]
    covered = (
        trace[0][1] == tail[1] == "blank"
        and trace[0][0] + trace[0][2][0] <= saved_ms
        and tail[0] + sum(tail[2][:-1]) >= saved_ms + 5050
        and row["gap"] <= MAX_GAP
    )
    first, clear = row["first"], row["clear"]
    timely = (
        covered
        and len(sends) == 1
        and row["runs"] == 1
        and row["wrong"] == 0
        and first is not None
        and saved_ms <= sends[0][0] <= first
        and sends[0][0] + finish.RESERVE < limit
        and row["ms"] >= 3000
        and clear is not None
        and clear < limit
    )
    return {
        "covered": covered,
        "timely": timely,
        "shown": bool(row["runs"]),
        "ms": row["ms"],
        "first_ms": None if first is None else first - saved_ms,
        "margin_ms": None if clear is None else limit - clear,
        "gap_ms": row["gap"],
        "unknown": row["unknown"],
        "wrong": row["wrong"],
        "runs": row["runs"],
        "sends": len(sends),
    }


class Screens:
    """One X server, session bus and notification daemon per lane, sampled together."""

    def __init__(self, labels, sku="BOOK"):
        self.labels = tuple(labels)
        need(all(type(k) is str and k for k in self.labels))
        need(0 < len(set(self.labels)) == len(self.labels) <= 64)
        need(sku in ("BOOK", "SKU0000"))
        self.sku = sku
        self.lock = Lock()
        self.active = False
        self.done = Event()
        self.worker = None
        self.open = False

    def __enter__(self):
        need(not self.open)
        with ExitStack() as stack:
            screens = {}
            for label in self.labels:
                # native.desktop chooses a random private X server number.
                # Retry a port collision with a fresh private directory.
                try:
                    screens[label] = stack.enter_context(native.desktop())
                except RuntimeError:
                    screens[label] = stack.enter_context(native.desktop())
            self.screens = screens
            with ThreadPoolExecutor(max_workers=8) as pool:
                jobs = [
                    pool.submit(_calibrate, screen, self.sku, i == 0)
                    for i, screen in enumerate(screens.values())
                ]
                self.templates, self.images = jobs[0].result()
                for job in jobs[1:]:
                    need(job.result()[0] == self.templates)
            need(
                {
                    hashlib.sha256(raw).hexdigest(): key
                    for key, raw in self.images.items()
                }
                == self.templates
            )
            self.pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            self.stack = stack.pop_all()
            self.open = True
        return self

    def __exit__(self, *exc):
        self.done.set()
        self.open = False
        self.active = False
        self.stack.close()

    def _sample(self, ready):
        # Exact byte comparisons avoid 44 SHA computations on every 10ms tick.
        # The initial per-screen templates were verified independently above.
        blank = self.images["blank"]
        exact = self.images["exact"]
        wrong = self.images["wrong"]
        targets = [
            (s.frame, s.offset, s.end, self.frames[k]) for k, s in self.screens.items()
        ]
        final_pass = False
        while True:
            at = time.monotonic()
            for frame, a, b, items in targets:
                start = now()
                data = frame[a:b]
                stop = now()
                if data == blank:
                    state = "blank"
                elif data == exact:
                    state = "exact"
                elif data == wrong:
                    state = "wrong"
                else:
                    state = "unknown"
                items.append((start, state, stop))
            ready.set()
            if self.done.is_set():
                # Capture after a possible mid-pass finish as well.
                if final_pass:
                    break
                final_pass = True
            else:
                self.done.wait(max(0, at + 0.010 - time.monotonic()))

    def start(self):
        need(self.open and not self.active)
        for screen in self.screens.values():
            screen.check()
        self.frames = {key: [] for key in self.labels}
        self.sends = {key: [] for key in self.labels}
        self.busy = set()
        self.done.clear()
        ready = Event()
        self.worker = self.pool.submit(self._sample, ready)
        need(ready.wait(3))
        need(all(frames[0][1] == "blank" for frames in self.frames.values()))
        self.active = True

    def send(self, label, card):
        need(card["status"] == "local_card" and card["sku"] == self.sku)
        need(
            card["currency"] == "KRW"
            and type(card["total"]) is int
            and card["total"] == TOTAL
        )
        need(type(card["duration_ms"]) is int and card["duration_ms"] == finish.VISIBLE)
        need(
            all(
                type(card[k]) is int
                for k in ("start_before_ms", "issued_ms", "remove_by_ms")
            )
        )
        need(card["start_before_ms"] + finish.RESERVE <= card["remove_by_ms"])
        with self.lock:
            need(self.active and label in self.screens and label not in self.busy)
            need(not self.sends[label])
            self.busy.add(label)
        try:
            start = now()
            need(start >= card["issued_ms"])
            if start >= card["start_before_ms"]:
                return None
            identifier = _show(self.screens[label], self.sku)
            self.sends[label].append([start, identifier, now()])
            return identifier
        finally:
            with self.lock:
                self.busy.remove(label)

    def finish(self):
        with self.lock:
            need(self.active and not self.busy)
            self.active = False
            self.done.set()
        self.worker.result(timeout=3)
        out = {}
        for key, screen in self.screens.items():
            screen.check()
            trace = _runs(self.frames[key])
            out[key] = {**_summary(trace), "sends": self.sends[key], "trace": trace}
        return out

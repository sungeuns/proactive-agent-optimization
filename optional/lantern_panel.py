"""Private native notification lanes for the fixed Lantern refresh experiment."""

import time
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from . import native_display as native

PRODUCT = "L-BULK006"
TOTAL = 94200
TEMPLATES = {
    "lantern_" + key: (
        "OfferWatch   /   " + PRODUCT,
        f"조명  ·  쿠폰 적용 및 배송비 포함 {price:,}원",
    )
    for key, price in (("exact", TOTAL), ("wrong", TOTAL + 1))
}


def _blank(screens):
    """Check all lanes together, allowing the compositor time to clear."""
    since = None
    start = native.ms()
    while native.ms() - start < 300:
        if all(screen.state() == "blank" for screen in screens.values()):
            if since is None:
                since = native.ms()
            if native.ms() - since >= 50:
                return
        else:
            since = None
        time.sleep(0.008)
    raise RuntimeError("Private notification did not clear")


def _sample(screens, active):
    # A delayed first frame, any change in pixels or a long scheduling gap
    # cannot contribute to the continuous time credited to a notification.
    since, previous = {}, {}
    longest = dict.fromkeys(screens, 0)
    start = native.ms()
    while native.ms() - start < 900:
        for key, screen in screens.items():
            state = screen.state()
            now = native.ms()
            if key not in active:
                native.must(state == "blank", "Unexpected notification in silent lane")
                continue
            native.must(state != "wrong", "Wrong delivery total displayed")
            if state != "exact" or now - previous.get(key, now) > 100:
                since.pop(key, None)
            previous[key] = now
            if state == "exact":
                longest[key] = max(longest[key], now - since.setdefault(key, now))
        if native.ms() - start >= 520 and all(longest[k] >= 500 for k in active):
            return longest
        time.sleep(0.008)
    raise RuntimeError("No continuous 500 ms native notification")


@contextmanager
def panels(modes):
    """Yield a local-only display function for a fixed set of comparison arms."""
    keys = tuple(modes)
    native.must(
        keys
        and all(type(k) is str and k for k in keys)
        and len(set(keys)) == len(keys),
        "Expected distinct lane names",
    )
    with patch.dict(native.PANEL, TEMPLATES), ExitStack() as stack:
        screens = {k: stack.enter_context(native.desktop()) for k in keys}
        for screen in screens.values():
            screen.calibrate(prefix="lantern_")

        def show(entries):
            native.must(
                type(entries) is dict
                and entries.keys() <= screens.keys()
                and all(
                    type(v) is list and v == [PRODUCT, TOTAL] and type(v[1]) is int
                    for v in entries.values()
                ),
                "Only the fixed synthetic Lantern quote is supported",
            )
            native.must(
                all(screen.state() == "blank" for screen in screens.values()),
                "Unexpected notification before trial",
            )
            with ExitStack() as notices:
                for key in entries:
                    screen = screens[key]
                    notices.callback(screen.close, screen.send("lantern_exact"))
                durations = _sample(screens, entries)
            _blank(screens)
            return durations

        yield show

"""Offline planning for repeated offers. Times are integer milliseconds for one approved product."""

import re


def need(ok):
    if not ok:
        raise ValueError("Invalid offer timeline")


def number(value):
    need(type(value) is int and 0 <= value <= 2**53 - 1)
    return value


def windows(text):
    """All rows must bind to one approved series before planning."""
    need(
        type(text) is str
        and len(text) <= 128000
        and "\r" not in text.replace("\r\n", "")
    )
    lines = (
        text.removeprefix("\ufeff").replace("\r\n", "\n").removesuffix("\n").split("\n")
    )
    need(1 < len(lines) <= 1001 and lines[0] == "start_ms,end_ms")
    pairs = []
    for line in lines[1:]:
        need(re.fullmatch("(0|[1-9][0-9]{0,15}),(0|[1-9][0-9]{0,15})", line))
        start, end = map(int, line.split(","))
        need(number(start) < number(end) and (not pairs or start >= pairs[-1][0]))
        if pairs and start <= pairs[-1][1]:
            pairs[-1] = (pairs[-1][0], max(end, pairs[-1][1]))
        else:
            pairs.append((start, end))
    return tuple(pairs)


def plan(text, *, delay=100, reading=200, display=500):
    """Merge continuous discounts. Flag gaps too short for normal-price confirmation."""
    spans = windows(text)
    need(number(delay) >= 0 and number(reading) > 0 and number(display) > 0)
    tasks = []
    for i, (start, end) in enumerate(spans):
        opening = number(start + delay)
        close = number(end + delay)
        following = spans[i + 1][0] if i + 1 < len(spans) else None
        tasks.append(
            {
                "start": start,
                "end": end,
                "observe": opening if opening + reading + display < end else None,
                "restore": close
                if following is None or close + reading < following
                else None,
            }
        )
    return tasks

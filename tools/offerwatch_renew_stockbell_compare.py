"""Local CSV replay. A price gap alone cannot establish an inventory return."""

import csv
import io
import json
import re
import sys
from pathlib import Path

DAY = 86400000
MAX_PRICE = 3000000000
LIMIT = 1048576


def need(value):
    if not value:
        raise ValueError("invalid inventory observation")


def number(s, minimum, maximum):
    need(re.fullmatch("0|[1-9][0-9]{0,9}", s) and minimum <= int(s) <= maximum)
    return int(s)


def parse(raw):
    need(0 < len(raw) <= LIMIT)
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    need("\r" not in text)
    reader = csv.reader(io.StringIO(text), strict=True)
    need(next(reader, None) == ["ms", "total", "state"])
    rows = []
    for when, value, kind in reader:
        at = number(when, 0, DAY)
        need(kind in ("ready", "held", "unknown", "end"))
        need(
            len(rows) < 4096
            and ((rows[-1][0] < at and rows[-1][2] != "end") if rows else at == 0)
        )
        if kind == "ready":
            total = number(value, 1, MAX_PRICE)
        else:
            need(not value)
            total = None
        rows.append((at, total, kind))
    need(len(rows) >= 2 and rows[-1][2] == "end")
    return rows


def compare(rows, cap, delay, cooldown):
    need(all(type(n) is int and 0 <= n <= DAY for n in (delay, cooldown)))
    need(type(cap) is int and 1 <= cap <= MAX_PRICE)
    events = []
    until = rows[-1][0]
    prev = rows[0]
    for at, value, kind in rows[1:]:
        if (value, kind) != prev[1:]:
            if events and events[-1]["end"] == until:
                events[-1]["end"] = at
            if (
                kind == "ready"
                and value <= cap
                and (prev[2] != "ready" or prev[1] > cap)
            ):
                events.append(
                    {
                        "start": at,
                        "end": until,
                        "total": value,
                        "kind": "price" if prev[2] == "ready" else prev[2],
                    }
                )
        prev = (at, value, kind)
    eligible = sum(e["kind"] != "unknown" for e in events)

    def replay(policy):
        free = 0
        issued = timely = unsupported = late = short = blocked = 0
        for e in events:
            if (
                e["kind"] != "price"
                and policy != "any"
                and (policy == "price" or e["kind"] != "held")
            ):
                continue
            t = e["start"] + delay
            if t < free:
                blocked += 1
            elif t >= e["end"]:
                late += 1
            else:
                free = t + cooldown
                issued += 1
                brief = t + 500 > e["end"]
                short += brief
                unsupported += e["kind"] == "unknown"
                timely += not brief and e["kind"] != "unknown"
        return {
            "issued": issued,
            "timely": timely,
            "missed": eligible - timely,
            "unsupported": unsupported,
            "late": late,
            "short": short,
            "blocked": blocked,
        }

    return {
        "cap": cap,
        "delay": delay,
        "cooldown": cooldown,
        "until": until,
        "events": events,
        "methods": {p: replay(p) for p in ("price", "any", "confirmed")},
    }


if __name__ == "__main__":
    try:
        filename, cap, delay, cooldown = sys.argv[1:]
        with Path(filename).open("rb") as f:
            rows = parse(f.read(LIMIT + 1))
        print(
            json.dumps(
                compare(
                    rows,
                    number(cap, 1, MAX_PRICE),
                    number(delay, 0, DAY),
                    number(cooldown, 0, DAY),
                ),
                separators=(",", ":"),
            )
        )
    except (ValueError, csv.Error, OSError):
        sys.exit("Check stock trace and comparison settings.")

"""Local CSV replay. A local replay of availability and amount for the requested basket size."""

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
        raise ValueError("invalid saleable quantity observation")


def number(s, minimum, maximum):
    need(re.fullmatch("0|[1-9][0-9]{0,9}", s) and minimum <= int(s) <= maximum)
    return int(s)


def parse(raw):
    need(0 < len(raw) <= LIMIT)
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    need("\r" not in text)
    reader = csv.reader(io.StringIO(text), strict=True)
    need(next(reader, None) == ["ms", "unit", "shipping", "available"])
    rows = []
    for when, unit, shipping, left in reader:
        at = number(when, 0, DAY)
        need(
            len(rows) < 4096
            and (rows[-1][0] < at and rows[-1][3] != "end" if rows else at == 0)
        )
        if left == "end":
            need(not unit and not shipping)
            rows.append((at, None, None, "end"))
        else:
            rows.append(
                (
                    at,
                    number(unit, 1, 30000000),
                    number(shipping, 0, 30000000),
                    None if left == "?" else number(left, 0, 999999),
                )
            )
    need(len(rows) >= 2 and rows[-1][3] == "end")
    return rows


def compare(rows, qty, cap, delay, cooldown):
    need(type(qty) is int and 1 <= qty <= 99)
    need(type(cap) is int and 1 <= cap <= MAX_PRICE)
    need(all(type(n) is int and 0 <= n <= DAY for n in (delay, cooldown)))
    until = rows[-1][0]

    def find(threshold):
        out = []
        prev = None
        for ms, u, fee, left in rows:
            total = u * qty + fee if u is not None else None
            now = None if left in (None, "end") else total <= cap and left >= threshold
            if (
                out
                and out[-1]["end"] == until
                and (not now or total != out[-1]["total"])
            ):
                out[-1]["end"] = ms
            if prev is False and now:
                out.append({"start": ms, "end": until, "total": total})
            prev = now
        return out

    actual = find(qty)
    ends = {e["start"]: e["end"] for e in actual}

    def policy(events):
        j = free = issued = timely = unsupported = stale = late = blocked = 0
        for e in events:
            at = e["start"] + delay
            match = ends.get(e["start"])
            wrong = 0
            if at < free:
                status = "blocked"
                blocked += 1
            elif at >= e["end"]:
                status = "late"
                late += 1
            else:
                status = "sent"
                free = at + cooldown
                issued += 1
                unsupported += match is None
                timely += match is not None and at + 500 <= match
                # Issued intervals do not overlap within a policy.
                while rows[j][0] < e["end"]:
                    a, _, _, n = rows[j]
                    b = rows[j + 1][0]
                    if b > at and n is not None and n < qty:
                        wrong += b - max(at, a)
                    j += 1
                stale += wrong
            e.update(at=at, status=status, match=match, stale=wrong)
        return {
            "events": events,
            "issued": issued,
            "timely": timely,
            "missed": len(actual) - timely,
            "unsupported": unsupported,
            "stale": stale,
            "late": late,
            "blocked": blocked,
        }

    return {
        "qty": qty,
        "cap": cap,
        "delay": delay,
        "cooldown": cooldown,
        "until": until,
        "methods": {"flag": policy(find(1)), "units": policy(actual)},
    }


if __name__ == "__main__":
    try:
        file, qty, cap, delay, cooldown = sys.argv[1:]
        with Path(file).open("rb") as f:
            rows = parse(f.read(LIMIT + 1))
        print(
            json.dumps(
                compare(
                    rows,
                    number(qty, 1, 99),
                    number(cap, 1, MAX_PRICE),
                    number(delay, 0, DAY),
                    number(cooldown, 0, DAY),
                ),
                separators=(",", ":"),
            )
        )
    except (ValueError, csv.Error, OSError):
        sys.exit("Check quantity trace and comparison settings.")

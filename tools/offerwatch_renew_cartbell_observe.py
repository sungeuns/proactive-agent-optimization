"""Convert four synchronized, bounded screen traces to the CartBell worksheet CSV."""

import json
import runpy
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve()
SCORE = HERE.with_name("score.py")
if HERE.name == "offerwatch_renew_cartbell_observe.py":
    SCORE = HERE.parents[1] / "optional/catch_renew_cartbell_score.py"
score = runpy.run_path(str(SCORE))["score"]
LIMIT = 16 * 1024 * 1024
HEADER = "run,id,name,duration_ms,cause,method,first_ms,valid_ms,stale_ms,late_ms"
METHODS = ("hook", "full", "check", "withdraw")
FIELDS = {"run", "id", "name", "cause", "start", "stop", "after", "until", "lanes"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate key")
    return obj


def label(text):
    require(type(text) is str and text and text.strip() == text, "bad label")
    require(
        text[0] not in "=+-@'＝＋－＠"
        and all(
            c not in "<>"
            and unicodedata.category(c)[0] != "C"
            and c not in "\u2028\u2029"
            for c in text
        )
        and len(text.encode("utf-16-le")) <= 240,
        "unsafe or long label",
    )
    return '"' + text.replace('"', '""') + '"'


def clock(n):
    return type(n) is int and 0 <= n < 2**63


def measure(samples, start, stop, after, until):
    require(type(samples) is list and 1 <= len(samples) <= 50000, "lane size")
    previous = anchor = start
    before = later = False
    for sample in samples:
        require(type(sample) is list and len(sample) == 3, "bad sample")
        a, b, state = sample
        require(
            clock(a) and clock(b) and previous <= a < b < until, "sample order or range"
        )
        previous = b
        require(state in ("exact", "blank", "unknown"), "wrong or invalid screen")
        if state != "unknown":
            # The true observation instant may be anywhere in its capture interval.
            require(b - anchor <= 100000, "blind interval over 100 ms")
            anchor = a
            before |= b < stop
            later |= a >= after
    require(before and later and until - anchor <= 100000, "incomplete coverage")
    s = score(samples, start, stop, after, until)
    return [s[key] for key in ("first", "valid", "stale", "late")]


def case(obj, seen):
    require(type(obj) is dict and obj.keys() == FIELDS, "bad fields")
    run, index = obj["run"], obj["id"]
    require(
        type(run) is int
        and run in (1, 2)
        and type(index) is int
        and 1 <= index < 2**31,
        "bad run/id",
    )
    require((run, index) not in seen, "duplicate run/id")
    seen.add((run, index))
    start, stop, after, until = dates = [
        obj[k] for k in ("start", "stop", "after", "until")
    ]
    require(
        all(map(clock, dates))
        and start < stop <= after < until
        and until - start <= 86400000000
        and until - after >= 500000,
        "bad window or less than 500 ms follow-up",
    )
    prefix = [
        run,
        index,
        label(obj["name"]),
        (stop - start) // 1000,
        label(obj["cause"]),
    ]
    lanes = obj["lanes"]
    require(type(lanes) is list and len(lanes) == 4, "four lanes required")
    for method, samples in zip(METHODS, lanes, strict=True):
        fields = [*prefix, method, *measure(samples, *dates)]
        yield ",".join("" if x is None else str(x) for x in fields)


def convert(raw):
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT, "expected up to 16 MiB")
    lines = raw.removesuffix(b"\n").split(b"\n", 1024)
    require(len(lines) <= 1024, "too many cases")
    output = [HEADER]
    seen = set()
    for n, line in enumerate(lines, 1):
        try:
            require(len(line) <= 4 * 1024 * 1024, "line over 4 MiB")
            obj = json.loads(line.decode("utf-8"), object_pairs_hook=unique)
            output.extend(case(obj, seen))
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"line {n}: {exc}") from exc
    result = ("\r\n".join(output) + "\r\n").encode("utf-8")
    require(len(result) <= 1048576, "CSV over 1 MiB")
    return result


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 1, "read JSONL on stdin")
        sys.stdout.buffer.write(convert(sys.stdin.buffer.read(LIMIT + 1)))
    except (ValueError, OSError) as error:
        sys.exit(f"Invalid observations: {error}")

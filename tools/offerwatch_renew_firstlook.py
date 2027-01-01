"""Score paired, eligible offer windows using only three relative local times."""

import json
import re
import sys

LIMIT = 31_536_000_000
HEADER = "window_ms,check_ms,signal_ms"
MAX_BYTES = 400000
KEYS = [
    "rows",
    "check",
    "signal",
    "combined",
    "rescued",
    "faster",
    "same",
    "slower",
    "lost",
    "missed",
]


def milliseconds(value):
    if isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,10}", value):
        value = int(value)
    if type(value) is not int or not 0 <= value <= LIMIT:
        raise ValueError("expected milliseconds from 0 to 31536000000")
    return value


def read_csv(raw):
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError("expected ASCII CSV up to 400000 bytes")
    lines = raw.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")
    if lines[0] != HEADER or not 2 <= len(lines) <= 10001:
        raise ValueError("expected window_ms,check_ms,signal_ms and 1 to 10000 rows")
    for row, line in enumerate(lines[1:], 2):
        try:
            window, check, signal = line.split(",")
            life = milliseconds(window)
            if life == 0:
                raise ValueError
            yield (
                life,
                None if check == "-" else milliseconds(check),
                None if signal == "-" else milliseconds(signal),
            )
        except ValueError:
            raise ValueError(f"invalid CSV row {row}") from None


def score(raw, lag, reserve):
    lag, reserve = milliseconds(lag), milliseconds(reserve)
    result = dict.fromkeys(KEYS, 0)
    for life, check, signal in read_csv(raw):
        # Integer endpoints. Equality at expiry always fails, even for reserve = 0.
        latest = life - lag - max(1, reserve)
        a = check is not None and check <= latest
        s = signal is not None and signal <= latest
        if a and s:
            category = (
                "faster"
                if signal < check
                else ("same" if signal == check else "slower")
            )
        elif a:
            category = "lost"
        elif s:
            category = "rescued"
        else:
            category = "missed"
        result["rows"] += 1
        result["check"] += a
        result["signal"] += s
        result["combined"] += a or s
        result[category] += 1
    return result


def main():
    try:
        if len(sys.argv) != 3:
            raise ValueError(
                "usage: python FirstLook.py lag_ms reserve_ms < windows.csv"
            )
        data = score(sys.stdin.buffer.read(MAX_BYTES + 1), *sys.argv[1:])
    except (ValueError, OSError):
        raise SystemExit(
            "Expected lag_ms reserve_ms and 1 to 10000 valid ASCII rows of window_ms,check_ms,signal_ms"
        ) from None
    print(json.dumps(data))


if __name__ == "__main__":
    main()

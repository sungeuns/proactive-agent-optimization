"""Local, deterministic one-worker estimate. No cart, price or network access."""

import json
import re
import sys

LIMIT = 262144
ROWS = 10000
DAY = 86400000
HEADER = "burst,at_ms,until_ms"
CONSENT = "--same-public-terms"
USAGE = "python3 -I -B -S Cost.py --same-public-terms --cart-ms 10 --valid-ms 1000 < requests.csv"


def need(ok):
    if not ok:
        raise ValueError("hold")


def integer(s, maximum, low=1):
    need(type(s) is str and re.fullmatch("0|[1-9][0-9]{0,7}", s))
    value = int(s)
    need(low <= value <= maximum)
    return value


def windows(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    lines = raw.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")
    need(2 <= len(lines) <= ROWS + 1 and lines[0] == HEADER)
    groups = []
    for line in lines[1:]:
        columns = line.split(",")
        need(len(columns) == 3)
        burst = integer(columns[0], ROWS)
        at = integer(columns[1], DAY, 0)
        until = integer(columns[2], DAY)
        if burst == len(groups) + 1:
            groups.append((until, []))
        need(burst == len(groups) and until == groups[-1][0])
        arrivals = groups[-1][1]
        need(not arrivals or at >= arrivals[-1])
        arrivals.append(at)
    return groups


def estimate(groups, cart_ms, reuse_ms, merge):
    """Finish events precede simultaneous arrivals. Each burst starts empty."""
    carts = ok = late = 0
    for until, arrivals in groups:
        finish = None
        for at in arrivals:
            if at >= until:
                late += 1
                continue
            # A hit never extends the freshness of a completed result.
            if not (merge and finish is not None and at < finish + reuse_ms):
                start = max(at, finish or 0)
                if start >= until:
                    late += 1
                    continue
                carts += 1
                finish = start + cart_ms
            if finish < until:
                ok += 1
            else:
                late += 1
    return {"carts": carts, "ok": ok, "late": late, "reuse_ms": reuse_ms}


def main(args, reader):
    # Require consent and both explicit durations before touching the input.
    need(len(args) == 5 and args.count(CONSENT) == 1)
    a, x, b, y = (token for token in args if token != CONSENT)
    need({a, b} == {"--cart-ms", "--valid-ms"})
    values = {a: x, b: y}
    cart = integer(values["--cart-ms"], 60000)
    valid = integer(values["--valid-ms"], 1000, 0)
    groups = windows(reader.read(LIMIT + 1))
    return {
        "requests": sum(len(rows) for _, rows in groups),
        "windows": len(groups),
        "cart_ms": cart,
        "valid_ms": valid,
        "own": estimate(groups, cart, 0, False),
        "merge": estimate(groups, cart, 0, True),
        "keep100": estimate(groups, cart, min(valid, 100), True),
        "keep1000": estimate(groups, cart, valid, True),
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["--help"]:
        print(USAGE)
        print(HEADER)
        print("Independent windows, one worker. Estimated counts only.")
    else:
        try:
            result = main(sys.argv[1:], sys.stdin.buffer)
        except (OSError, ValueError):
            print('{"state":"hold"}')
            raise SystemExit(2) from None
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))

"""Choose a local launch offset from earlier setup observations in milliseconds."""

import json
import sys
from statistics import median


def estimate(history):
    if not history:
        return 0
    if any(type(v) is not int or not 0 <= v <= 60000 for v in history):
        raise ValueError("invalid setup time")
    return max(75, min(300, int(median(history[-5:]))))


def plan(term, history):
    if type(term) is not int or not 0 <= term <= 60000:
        raise ValueError("invalid term")
    lead = estimate(history)
    return {
        "setup_ms": lead,
        "start_after_ms": max(0, term - lead),
        "earliest_write_ms": term,
    }


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("provide JSON via stdin")
    data = sys.stdin.buffer.read(65537)
    if len(data) > 65536:
        raise SystemExit("too much input")
    try:
        row = json.loads(data)
        if (
            not isinstance(row, dict)
            or set(row) != {"term_ms", "setup_ms"}
            or not isinstance(row["setup_ms"], list)
        ):
            raise ValueError
        print(json.dumps(plan(row["term_ms"], row["setup_ms"])))
    except (ValueError, TypeError, RecursionError):
        raise SystemExit(
            "expected term_ms and a list of earlier setup_ms values"
        ) from None

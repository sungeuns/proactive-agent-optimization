"""Compare observed displays on paired, consented watch windows. Aggregate only."""

import io
import json
import re
import sys
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[1] / "examples/lantern/circle-audit.csv"
ARMS = ("old", "new")
FIELDS = ("complete", "count", "first_ms", "krw", "match")
HEADER = ["window", "eligible", "start_ms", "end_ms", "expected_krw"] + [
    f"{arm}_{field}" for arm in ARMS for field in FIELDS
]
BAD = ("duplicate", "forbidden", "mismatch", "early", "expired", "wrong_price")
MAX_BYTES = 32 * 1024 * 1024


def require(ok):
    if not ok:
        raise ValueError("Invalid paired audit input")


def number(raw, maximum=2**53 - 1):
    require(re.fullmatch(r"(0|[1-9][0-9]{0,15})", raw))
    value = int(raw)
    require(value <= maximum)
    return value


def observation(fields, eligible, start, end, expected):
    complete, count, first, price, match = fields
    complete, count = number(complete, 1), number(count, 1_000_000)
    if not count:
        require(first == price == match == "")
        return complete, "missing" if eligible else "quiet"
    first, price, match = number(first), number(price), number(match, 1)
    if count > 1:
        return complete, "duplicate"
    if not eligible:
        return complete, "forbidden"
    if not match:
        return complete, "mismatch"
    if first < start:
        return complete, "early"
    if first >= end:
        return complete, "expired"
    return complete, "valid" if price == expected else "wrong_price"


def audit(data):
    require(type(data) is bytes and len(data) <= MAX_BYTES)
    text = data.decode("utf-8-sig")
    require('"' not in text and "\r" not in text.replace("\r\n", ""))
    reader = io.StringIO(text, newline=None)
    require(reader.readline().removesuffix("\n") == ",".join(HEADER))
    seen = set()
    counts = dict.fromkeys(("both", "lost", "gained", "neither"), 0)
    losses = dict.fromkeys(("missing", *(x for x in BAD if x != "forbidden")), 0)
    invalid = {arm: dict.fromkeys(BAD, 0) for arm in ARMS}
    missing = dict.fromkeys(ARMS, 0)
    unknown = controls = incomplete_controls = 0
    for line in reader:
        require(len(line) <= 256)
        row = line.removesuffix("\n").split(",")
        require(len(row) == len(HEADER) and len(seen) < 200_000)
        window, eligible, start, end, price = row[:5]
        require(re.fullmatch(r"w[0-9]{8}", window) and window not in seen)
        seen.add(window)
        eligible, start, end = number(eligible, 1), number(start), number(end)
        require(start < end)
        if eligible:
            expected = number(price)
        else:
            require(price == "")
            expected = None
        observations = [
            observation(group, eligible, start, end, expected)
            for group in (row[5:10], row[10:])
        ]
        for arm, (complete, reason) in zip(ARMS, observations):
            missing[arm] += 1 - complete
            if reason in BAD:
                invalid[arm][reason] += 1
        paired = all(item[0] for item in observations)
        if not eligible:
            controls += 1
            incomplete_controls += not paired
        elif not paired:
            unknown += 1
        else:
            old, new = (item[1] for item in observations)
            if old == "valid" and new != "valid":
                losses[new] += 1
                counts["lost"] += 1
            elif old == "valid":
                counts["both"] += 1
            elif new == "valid":
                counts["gained"] += 1
            else:
                counts["neither"] += 1
    require(seen)
    paired = sum(counts.values())
    return {
        "rows": len(seen),
        "paired_eligible": paired,
        "incomplete_eligible": unknown,
        "controls": controls,
        "incomplete_controls": incomplete_controls,
        "incomplete_by_arm": missing,
        "old_valid": counts["both"] + counts["lost"],
        "new_valid": counts["both"] + counts["gained"],
        "paired": counts,
        "loss_reason": losses,
        "observed_invalid": invalid,
    }


def main(args):
    try:
        require(len(args) <= 1)
        path = Path(args[0]) if args else SAMPLE
        require(path.is_file())
        with path.open("rb") as stream:
            result = audit(stream.read(MAX_BYTES + 1))
    except (OSError, ValueError):
        print("입력 파일과 CSV 형식을 확인하세요.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
